# -*- coding: utf-8 -*-
"""
小鼠标 PointerCoach · v0.2 原型
一个“站在你旁边指路的 AI 教练”：全屏透明覆盖层 + 虚拟光标 + 标注卡 + 语音
+ 录制剧本 + 教练模式（手把手 → 只提醒 → 考核）+ ✍「输入需求 → AI 写剧本 → 立即带练」。

运行：  python pointer_coach.py                      （打开主菜单）
        python pointer_coach.py run 某剧本.json      （直接开始带练）
        python pointer_coach.py record "剧本名" "软件"（直接开始录制）

热键（带练中）： F8 下一步 | F7 上一步 | F9 重听/看提示 | F10 隐藏 | F11 语音开关 | F12 退出
热键（录制中）： F6 在鼠标位置采集一步 | F5 自动定位（OCR 找屏幕文字/高亮条）| F7 撤销上一步 | F12 保存并完成
依赖：PySide6（已装在项目内 libs 目录） + Pillow（渲染）+ 可选 winocr/opencv（视觉自动定位）
"""
import os
import sys

APP_DIR = os.path.dirname(os.path.abspath(__file__))
LIBS_DIR = os.path.join(APP_DIR, "libs")
if os.path.isdir(LIBS_DIR) and LIBS_DIR not in sys.path:
    sys.path.insert(0, LIBS_DIR)

# 让 Qt 按物理像素工作，和 Windows 光标坐标 / 截图坐标保持一致
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")
os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR", "0")
os.environ.setdefault("QT_SCALE_FACTOR", "1")

import base64
import ctypes
import json
import math
import re
import subprocess
import time
import traceback
from ctypes import wintypes

from PIL import ImageGrab

from PySide6.QtCore import Qt, QTimer, QPointF, QRect
from PySide6.QtGui import (QColor, QGuiApplication, QImage, QPainter, QPen, QPixmap,
                           QPolygonF)
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

import render as R

try:
    import vision_locate as V
except Exception:  # 没装 winocr/opencv 时，F5 自动定位与 locate 字段自动指路不可用
    V = None

SCRIPTS_DIR = os.path.join(APP_DIR, "scripts")
if os.path.basename(APP_DIR).lower() == "scripts":  # 作为 Agent Skill 打包时，剧本就放在同一 scripts 目录
    SCRIPTS_DIR = APP_DIR
os.makedirs(SCRIPTS_DIR, exist_ok=True)
PROGRESS_FILE = os.path.join(APP_DIR, "progress.json")

VK = {"F5": 0x74, "F6": 0x75, "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B}
user32 = ctypes.windll.user32


# ----------------------------------------------------------------------------
# 基础工具
# ----------------------------------------------------------------------------
def cursor_pos():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def force_foreground(win):
    """从后台（热键触发）弹出的对话框也能抢到前台焦点"""
    try:
        hwnd = int(win.winId())
        k32 = ctypes.windll.kernel32
        fg = user32.GetForegroundWindow()
        tid_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        tid_me = k32.GetCurrentThreadId()
        attached = False
        if tid_fg and tid_fg != tid_me:
            attached = bool(user32.AttachThreadInput(tid_me, tid_fg, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
        if attached:
            user32.AttachThreadInput(tid_me, tid_fg, False)
        win.activateWindow()
        win.raise_()
    except Exception:
        pass


def load_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_script(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_progress():
    d = load_json(PROGRESS_FILE, {})
    return d if isinstance(d, dict) else {}


# ----------------------------------------------------------------------------
# 「输入需求 → AI 写剧本」：提示词拼装 / 抠 JSON / 保存
# ----------------------------------------------------------------------------
PROMPT_TEMPLATE = """你是一位耐心、严格的软件操作教练。请把下面这个任务整理成「小鼠标 PointerCoach」带练剧本 JSON。

软件 / 主题：{software}
我想做什么：{need}
{extra}
只输出 JSON，不要任何解释，格式如下：
{{
  "title": "软件名 · 这次练什么（一句话）",
  "software": "软件名与版本（不确定写软件名）",
  "description": "一句话说明 + 坐标为估计，建议录制校正",
  "steps": [
    {{
      "title": "步骤标题（≤12字，动词开头）",
      "action": "具体怎么操作：点哪里 / 输入什么 / 快捷键（≤30字）",
      "why": "为什么这样做、不做会怎样（≤25字）",
      "en": "这一步对应的英文菜单名/术语（没有就留空）",
      "command": "命令名或快捷键（没有就留空）",
      "rx": 0.0,
      "ry": 0.0
    }}
  ]
}}

要求：
1. 按真实操作顺序，一步只做一件事，太长的步骤拆开；
2. rx / ry 是 0~1 的屏幕相对位置估计（左=0、右=1；上=0、下=1），看不出就给 0.5；
3. 不确定的地方在 action 末尾加「（待核对）」，不要编造菜单名；
4. 只输出 JSON。
"""


def build_prompt(software, need, material=""):
    extra = ""
    if material:
        extra = "\n补充材料（视频字幕 / 口播稿 / 笔记）：\n" + material + "\n"
    return PROMPT_TEMPLATE.format(software=software or "（未填）", need=need or "（未填）", extra=extra)


def extract_script_json(text):
    """从 AI 回复里抠出剧本 JSON 并做基本校验，返回 dict；失败抛 ValueError。"""
    t = (text or "").strip()
    if not t:
        raise ValueError("内容为空：先把 AI 返回的 JSON 粘贴进来")
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    i = t.find("{")
    if i < 0:
        raise ValueError("没有找到 JSON 对象（要 { 开头、} 结尾）")
    dec = json.JSONDecoder()
    data, last_err, pos = None, None, i
    while pos >= 0:  # 从每个 { 起尝试解析，取第一个带 steps 的对象（容忍前后废话/花括号）
        try:
            obj, _end = dec.raw_decode(t[pos:])
            if isinstance(obj, dict) and "steps" in obj:
                data = obj
                break
        except Exception as e:
            last_err = e
        pos = t.find("{", pos + 1)
    if data is None:
        raise ValueError("JSON 解析失败：%s" % (last_err or "没找到含 steps 的对象"))
    if not isinstance(data, dict):
        raise ValueError("顶层必须是 JSON 对象 {…}")
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("steps 是空的：至少要有一条步骤")
    clean = []
    for k, s in enumerate(steps, 1):
        if not isinstance(s, dict):
            continue
        action = str(s.get("action") or "").strip()
        if not action:
            continue
        step = {"title": str(s.get("title") or "").strip() or ("步骤 %d" % k), "action": action}
        for key in ("why", "en", "command", "voice"):
            if s.get(key):
                step[key] = str(s[key]).strip()
        for key in ("rx", "ry", "x", "y"):
            if isinstance(s.get(key), (int, float)):
                step[key] = s[key]
        if not any(k in step for k in ("rx", "ry", "x", "y")):
            step["rx"], step["ry"] = 0.5, 0.5
        if isinstance(s.get("check"), dict):
            step["check"] = s["check"]
        clean.append(step)
    if not clean:
        raise ValueError("没有一条有效步骤（每条至少要 title + action）")
    data["steps"] = clean
    return data


def save_new_script(data):
    """把剧本写进 SCRIPTS_DIR，返回文件绝对路径（自动避开重名）。"""
    title = str(data.get("title") or "AI 剧本")
    safe = re.sub(r'[\\/:*?"<>|\s]+', "_", title).strip("_")[:40] or "AI剧本"
    fn = safe + ".json"
    i = 2
    while os.path.exists(os.path.join(SCRIPTS_DIR, fn)):
        fn = "%s_%d.json" % (safe, i)
        i += 1
    path = os.path.join(SCRIPTS_DIR, fn)
    save_json(path, data)
    return path


def resolve_target(step, sw, sh):
    if "x" in step and "y" in step:
        return int(step["x"]), int(step["y"])
    return int(float(step.get("rx", 0.5)) * sw), int(float(step.get("ry", 0.5)) * sh)


def fmt_time(sec):
    sec = int(max(0, sec))
    return "%02d:%02d" % (sec // 60, sec % 60)


def to_pixmap(pil_img):
    """PIL(RGBA/RGB) → QPixmap"""
    if pil_img.mode == "RGBA":
        data = pil_img.tobytes("raw", "RGBA")
        qimg = QImage(data, pil_img.width, pil_img.height, pil_img.width * 4,
                      QImage.Format_RGBA8888).copy()
    else:
        p = pil_img.convert("RGB")
        data = p.tobytes("raw", "RGB")
        qimg = QImage(data, p.width, p.height, p.width * 3, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


def pill_pix(text, **kw):
    kw["raw"] = True
    img, w, h = R.render_pill(text, **kw)
    return to_pixmap(img), w, h


# ----------------------------------------------------------------------------
# 语音播报（Windows 自带 SAPI，走 PowerShell，不阻塞界面）
# ----------------------------------------------------------------------------
class Speaker:
    def __init__(self):
        self.enabled = True
        self.proc = None

    def say(self, text):
        if not self.enabled or not text:
            return
        self.stop()
        try:
            b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
            ps = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "foreach ($v in $s.GetInstalledVoices()) { if ($v.VoiceInfo.Culture.Name -like 'zh*') "
                "{ $s.SelectVoice($v.VoiceInfo.Name); break } }; "
                "$s.Rate = 1; "
                "$s.Speak([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%s')));" % b64
            )
            self.proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                 "-Command", ps],
                creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            self.proc = None

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:
                pass
        self.proc = None


# ----------------------------------------------------------------------------
# 对话框：录制前问剧本名
# ----------------------------------------------------------------------------
class AskRecordDialog(QDialog):
    def __init__(self):
        super().__init__(None)
        self.setWindowTitle("录制新剧本")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setModal(True)
        self.setFixedWidth(470)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 16)
        lay.setSpacing(6)

        t = QLabel("录制新剧本")
        t.setObjectName("h1s")
        lay.addWidget(t)
        s = QLabel("边看视频边录：把鼠标移到要点的地方，按 F6 采集。")
        s.setObjectName("hint")
        lay.addWidget(s)
        lay.addSpacing(8)
        lay.addWidget(QLabel("剧本名称（必填，如：UG 草图 · 画圆角矩形）"))
        self.e1 = QLineEdit()
        lay.addWidget(self.e1)
        lay.addSpacing(6)
        lay.addWidget(QLabel("用的软件 / 主题（可空，如：UG NX 12）"))
        self.e2 = QLineEdit()
        lay.addWidget(self.e2)
        lay.addSpacing(14)

        row = QHBoxLayout()
        row.addStretch(1)
        b_cancel = QPushButton("取消 (Esc)")
        b_cancel.setAutoDefault(False)
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("开始录制 (Enter)")
        b_ok.setObjectName("primary")
        b_ok.setAutoDefault(False)
        b_ok.clicked.connect(self._ok)
        row.addWidget(b_cancel)
        row.addWidget(b_ok)
        lay.addLayout(row)

        self.e1.returnPressed.connect(self.e2.setFocus)
        self.e2.returnPressed.connect(self._ok)

    def showEvent(self, ev):
        super().showEvent(ev)
        QTimer.singleShot(0, lambda: force_foreground(self))
        self.e1.setFocus()

    def _ok(self):
        if not self.e1.text().strip():
            self.e1.setFocus()
            return
        self.accept()

    def values(self):
        return {"title": self.e1.text().strip(), "software": self.e2.text().strip()}


# ----------------------------------------------------------------------------
# 对话框：输入需求 → AI 写剧本 → 保存并带练
# ----------------------------------------------------------------------------
class PromptDialog(QDialog):
    def __init__(self):
        super().__init__(None)
        self.saved_path = None
        self.setWindowTitle("小鼠标 · 输入需求，AI 写剧本")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setModal(True)
        self.setFixedWidth(560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 16)
        lay.setSpacing(5)

        t = QLabel("告诉小鼠标：你想练什么操作？")
        t.setObjectName("h1s")
        lay.addWidget(t)
        s = QLabel("① 填需求 → ② 复制提示词粘贴给豆包/DeepSeek 等 → ③ 把它返回的 JSON 粘回下面 → ④ 保存并开始带练")
        s.setObjectName("hint")
        s.setWordWrap(True)
        s.setFixedWidth(512)
        lay.addWidget(s)
        lay.addSpacing(4)

        l1 = QLabel("软件 / 主题（如：UG NX 12 · 草图）")
        l1.setObjectName("hint")
        lay.addWidget(l1)
        self.e_sw = QLineEdit()
        lay.addWidget(self.e_sw)

        l2 = QLabel("我想做什么（一句话说清目标）")
        l2.setObjectName("hint")
        lay.addWidget(l2)
        self.e_need = QLineEdit()
        self.e_need.setPlaceholderText("例：画一个 60×40、四角圆角 R5 的矩形，再拉伸 10mm")
        lay.addWidget(self.e_need)

        l3 = QLabel("补充材料（可空：视频字幕 / 口播稿 / 你的笔记）")
        l3.setObjectName("hint")
        lay.addWidget(l3)
        self.e_mat = QPlainTextEdit()
        self.e_mat.setFixedHeight(58)
        self.e_mat.setPlaceholderText("直接粘贴字幕或笔记…")
        lay.addWidget(self.e_mat)
        lay.addSpacing(2)

        rowc = QHBoxLayout()
        self.b_copy = QPushButton("① 复制提示词给 AI")
        self.b_copy.setAutoDefault(False)
        self.b_copy.setCursor(Qt.PointingHandCursor)
        self.b_copy.clicked.connect(self.copy_prompt)
        self.lb_copy = QLabel("")
        self.lb_copy.setObjectName("small")
        rowc.addWidget(self.b_copy)
        rowc.addWidget(self.lb_copy, 1)
        lay.addLayout(rowc)
        lay.addSpacing(4)

        l4 = QLabel("把 AI 返回的 JSON 粘贴到这里（带 ```json 代码块也行）")
        l4.setObjectName("hint")
        lay.addWidget(l4)
        self.e_json = QPlainTextEdit()
        self.e_json.setFixedHeight(112)
        self.e_json.setPlaceholderText('{"title": "...", "steps": [ ... ]}')
        lay.addWidget(self.e_json)
        self.lb_err = QLabel("")
        self.lb_err.setObjectName("small")
        self.lb_err.setWordWrap(True)
        self.lb_err.setFixedWidth(512)
        lay.addWidget(self.lb_err)
        lay.addSpacing(8)

        row = QHBoxLayout()
        row.addStretch(1)
        b_cancel = QPushButton("取消 (Esc)")
        b_cancel.setAutoDefault(False)
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("② 保存剧本并开始带练")
        b_ok.setObjectName("primary")
        b_ok.setAutoDefault(False)
        b_ok.clicked.connect(self._ok)
        row.addWidget(b_cancel)
        row.addWidget(b_ok)
        lay.addLayout(row)

    def showEvent(self, ev):
        super().showEvent(ev)
        QTimer.singleShot(0, lambda: force_foreground(self))
        self.e_sw.setFocus()

    def _prompt(self):
        return build_prompt(self.e_sw.text().strip(), self.e_need.text().strip(),
                            self.e_mat.toPlainText().strip())

    def copy_prompt(self):
        if not self.e_need.text().strip():
            self.lb_err.setText("⚠ 先写一句「我想做什么」。")
            self.e_need.setFocus()
            return
        QApplication.clipboard().setText(self._prompt())
        self.lb_copy.setText("✅ 已复制，去粘贴给 AI，再把 JSON 粘回下面")
        self.lb_err.setText("")
        self.e_json.setFocus()

    def _ok(self):
        try:
            data = extract_script_json(self.e_json.toPlainText())
        except Exception as e:
            self.lb_err.setText("⚠ " + str(e))
            self.e_json.setFocus()
            return
        sw = self.e_sw.text().strip()
        need = self.e_need.text().strip()
        if not data.get("title"):
            data["title"] = ((sw + " · ") if sw else "") + (need[:16] or "AI 剧本")
        if not data.get("software") and sw:
            data["software"] = sw
        self.saved_path = save_new_script(data)
        self.accept()


# ----------------------------------------------------------------------------
# 对话框：录制单步
# ----------------------------------------------------------------------------
class StepDialog(QDialog):
    FIELDS = [
        ("title", "标题（这一步做什么，如：新建草图）"),
        ("action", "操作说明（具体点哪里、输入什么）"),
        ("why", "小提示 / 为什么这样（可空）"),
        ("en", "英文对照 / 术语（可空，如 Sketch）"),
        ("command", "命令 / 快捷键（可空，如 S）"),
    ]

    def __init__(self, px, py, n, pref_title=None):
        super().__init__(None)
        self.setWindowTitle("小鼠标 · 录制第 %d 步" % n)
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setModal(True)
        self.setFixedWidth(540)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(4)

        t = QLabel("第 %d 步  ·  目标位置 (%d, %d)%s" % (n, px, py,
                  "  ·  F5 自动定位" if pref_title else ""))
        t.setObjectName("sub")
        lay.addWidget(t)
        lay.addSpacing(4)

        self.edits = {}
        for key, label in self.FIELDS:
            l = QLabel(label)
            l.setObjectName("hint")
            lay.addWidget(l)
            e = QLineEdit()
            lay.addWidget(e)
            lay.addSpacing(4)
            self.edits[key] = e
        self.edits["title"].setText(pref_title if pref_title else ("步骤 %d" % n))

        edits = [self.edits[k] for k, _ in self.FIELDS]
        for i, e in enumerate(edits):
            if i + 1 < len(edits):
                e.returnPressed.connect(edits[i + 1].setFocus)
            else:
                e.returnPressed.connect(self._ok)

        tip = QLabel("回车 = 下一项 / 保存，Esc = 取消。填完后鼠标点选即可。")
        tip.setObjectName("small")
        lay.addWidget(tip)
        lay.addSpacing(8)

        row = QHBoxLayout()
        row.addStretch(1)
        b_cancel = QPushButton("取消 (Esc)")
        b_cancel.setAutoDefault(False)
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("保存这一步 (Enter)")
        b_ok.setObjectName("primary")
        b_ok.setAutoDefault(False)
        b_ok.clicked.connect(self._ok)
        row.addWidget(b_cancel)
        row.addWidget(b_ok)
        lay.addLayout(row)
        self.edits["title"].setFocus()
        self.edits["title"].selectAll()

    def showEvent(self, ev):
        super().showEvent(ev)
        QTimer.singleShot(0, lambda: force_foreground(self))
        self.edits["title"].setFocus()
        self.edits["title"].selectAll()

    def _ok(self):
        self.accept()

    def values(self):
        return {k: e.text().strip() for k, e in self.edits.items()}


# ----------------------------------------------------------------------------
# F5 自动定位：OCR 结果挑选框（点选一条 → 用其中心当目标点）
# ----------------------------------------------------------------------------
class OcrPickDialog(QDialog):
    """截屏 OCR 出的文字列表 + 可选的菜单高亮条检测结果，点选一条即定位。"""

    def __init__(self, entries, highlight=None):
        super().__init__(None)
        self.setWindowTitle("小鼠标 · 自动定位（F5）")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setModal(True)
        self.setFixedWidth(640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(6)
        t = QLabel("选一条作为这一步的目标点（回车确认，双击也行）。" +
                   ("高亮条已自动检测到，置顶显示。" if highlight else "") +
                   "其余按离鼠标远近排序。")
        t.setObjectName("sub")
        lay.addWidget(t)
        self.search = QLineEdit()
        self.search.setPlaceholderText("输入关键词过滤（如 Element）…")
        lay.addWidget(self.search)
        self.lst = QListWidget()
        self.lst.setFixedHeight(330)
        lay.addWidget(self.lst)
        self._entries = entries
        self._highlight = highlight
        self.search.textChanged.connect(self._filter)
        self.lst.itemDoubleClicked.connect(lambda *a: self.accept())
        self._filter("")
        self.lst.setCurrentRow(0)
        row = QHBoxLayout()
        row.addStretch(1)
        b1 = QPushButton("取消 (Esc)")
        b1.setAutoDefault(False)
        b1.clicked.connect(self.reject)
        b2 = QPushButton("用这条 (Enter)")
        b2.setObjectName("primary")
        b2.setAutoDefault(False)
        b2.clicked.connect(self.accept)
        row.addWidget(b1)
        row.addWidget(b2)
        lay.addLayout(row)

    def _filter(self, kw):
        self.lst.clear()
        kw = kw.strip().lower()
        if self._highlight and (not kw or kw in "高亮 highlight menu"):
            cx, cy = self._highlight["center"]
            it = QListWidgetItem("★ 菜单高亮条（自动检测）  (%d, %d)" % (int(cx), int(cy)))
            it.setData(Qt.UserRole, {"kind": "highlight", "center": self._highlight["center"],
                                     "text": "高亮菜单项", "bbox": self._highlight["bbox"]})
            self.lst.addItem(it)
        for e in self._entries:
            txt = e["text"]
            if kw and kw not in txt.lower():
                continue
            cx, cy = e["center"]
            item = QListWidgetItem("%-46s   (%d, %d)" % (txt[:46], int(cx), int(cy)))
            item.setData(Qt.UserRole, {"kind": "text", "center": e["center"],
                                       "text": txt, "bbox": e["bbox"]})
            self.lst.addItem(item)
        if self.lst.count():
            self.lst.setCurrentRow(0)

    def picked(self):
        it = self.lst.currentItem()
        return it.data(Qt.UserRole) if it else None


# ----------------------------------------------------------------------------
# 主窗口（剧本列表 + 录制入口）
# ----------------------------------------------------------------------------
class Launcher(QWidget):
    def __init__(self, ctrl):
        super().__init__()
        self.ctrl = ctrl
        self.scripts = []
        self.setWindowTitle("小鼠标 · AI 教练  PointerCoach")
        self.setFixedWidth(480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 18)
        lay.setSpacing(6)

        h1 = QLabel("小鼠标 PointerCoach")
        h1.setObjectName("h1")
        lay.addWidget(h1)
        sub = QLabel("站在你旁边、会看会诊、会慢慢放手的 AI 教练  ·  v0.2")
        sub.setObjectName("sub")
        lay.addWidget(sub)
        step = QLabel("① 选剧本（或 ✍ 输入需求让 AI 写）   →   ② 点「开始带练」   →   ③ 跟着光标按 F8 一步步做")
        step.setObjectName("hint")
        step.setWordWrap(True)
        step.setFixedWidth(432)
        lay.addWidget(step)
        lay.addSpacing(4)

        self.listw = QListWidget()
        self.listw.setFixedHeight(252)
        self.listw.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.listw.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.listw.setWordWrap(True)
        self.listw.setSpacing(2)
        self.listw.itemDoubleClicked.connect(lambda _i: self.start_selected())
        lay.addWidget(self.listw)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        self.b_start = QPushButton("▶ 开始带练")
        self.b_start.setObjectName("primary")
        self.b_start.setCursor(Qt.PointingHandCursor)
        self.b_start.clicked.connect(self.start_selected)
        self.b_rec = QPushButton("● 录制新剧本")
        self.b_rec.setCursor(Qt.PointingHandCursor)
        self.b_rec.clicked.connect(self.start_record)
        row1.addWidget(self.b_start, 1)
        row1.addWidget(self.b_rec, 1)
        lay.addLayout(row1)

        self.b_ai = QPushButton("✍ 输入需求 · 让 AI 写剧本")
        self.b_ai.setCursor(Qt.PointingHandCursor)
        self.b_ai.clicked.connect(self.start_prompt)
        lay.addWidget(self.b_ai)
        lay.addSpacing(2)

        row2 = QHBoxLayout()
        b_open = QPushButton("打开剧本文件夹")
        b_open.setObjectName("link")
        b_open.setCursor(Qt.PointingHandCursor)
        b_open.clicked.connect(lambda: os.startfile(SCRIPTS_DIR))
        b_refresh = QPushButton("刷新列表")
        b_refresh.setObjectName("link")
        b_refresh.setCursor(Qt.PointingHandCursor)
        b_refresh.clicked.connect(self.refresh)
        row2.addWidget(b_open)
        row2.addStretch(1)
        row2.addWidget(b_refresh)
        lay.addLayout(row2)
        lay.addSpacing(6)

        for t in ("带练热键：F8 下一步 · F7 上一步 · F9 重听/看提示 · F10 隐藏 · F11 语音开关 · F12 退出",
                  "录制热键：鼠标移到目标位置 → F6 采集一步 · F7 撤销 · F12 保存并完成",
                  "教练模式：第 1 遍「手把手」→ 第 2 遍「只提醒」→ 第 3 遍起「考核」，提示自动变少。"):
            l = QLabel(t)
            l.setObjectName("small")
            l.setWordWrap(True)
            l.setFixedWidth(432)
            lay.addWidget(l)

        self.status = QLabel("提示：第一次用先选一个自带剧本（演示坐标），按 F8 一步步做。")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        self.status.setFixedWidth(432)
        lay.addSpacing(6)
        lay.addWidget(self.status)
        self.refresh()

    def set_status(self, text):
        self.status.setText(text)

    def refresh(self):
        os.makedirs(SCRIPTS_DIR, exist_ok=True)
        prog = load_progress()
        self.listw.clear()
        self.scripts = []
        for fn in sorted(os.listdir(SCRIPTS_DIR)):
            if not fn.lower().endswith(".json"):
                continue
            path = os.path.join(SCRIPTS_DIR, fn)
            data = load_json(path)
            if not isinstance(data, dict):
                continue
            self.scripts.append(path)
            n = int(prog.get(fn, {}).get("sessions", 0))
            tag = "已练 %d 遍" % n if n else "未练过"
            item = QListWidgetItem("  %s\n  %s" % (data.get("title", fn), tag))
            item.setData(Qt.UserRole, path)
            self.listw.addItem(item)
        if self.scripts:
            self.listw.setCurrentRow(0)
        else:
            self.listw.addItem("  （还没有剧本，点下面「录制新剧本」）")
        self.layout().activate()
        self.adjustSize()
        self.setFixedWidth(480)

    def start_selected(self):
        item = self.listw.currentItem()
        path = item.data(Qt.UserRole) if item is not None else None
        if not path:
            self.set_status("请先在列表里选一个剧本（没有的话点「录制新剧本」）。")
            return
        self.ctrl.start_path(path)

    def start_record(self):
        self.ctrl.start_record()

    def start_prompt(self):
        self.ctrl.start_prompt()

    def closeEvent(self, ev):
        if self.ctrl.overlay is None:
            QApplication.quit()
        else:
            ev.ignore()


# ----------------------------------------------------------------------------
# 覆盖层：带练 & 录制
# ----------------------------------------------------------------------------
class Overlay(QWidget):
    MODE_NAMES = {0: "手把手", 1: "只提醒", 2: "考核"}

    def __init__(self, ctrl, script_path=None, record=False, info=None):
        flags = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool |
                 Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.ctrl = ctrl
        self.speaker = ctrl.speaker
        self.record = record
        self.closed = False
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

        scr = QGuiApplication.primaryScreen().geometry()
        self.sw, self.sh = scr.width(), scr.height()
        self.setGeometry(0, 0, self.sw, self.sh)

        # ---- 静态贴图 ----
        self.brand_pix, _, _ = pill_pix("小鼠标 · AI 教练", size=10, pad_x=10, pad_y=5,
                                        fg=(125, 211, 252), border=(30, 64, 100, 200), border_w=1)
        self.restore_pix, _, _ = pill_pix("引导已隐藏 · 按 F10 恢复", size=11, pad_x=12, pad_y=6,
                                          fg=(248, 250, 252))
        cur_img, self.hx, self.hy = R.render_cursor(raw=True)
        self.cursor_pix = to_pixmap(cur_img)
        self.pulse_pix = [to_pixmap(f) for f in R.render_pulse_frames(raw=True)]

        # ---- 状态 ----
        self.hidden = False
        self.finished = False
        self.rec_form_open = False
        self.rec_steps = []
        self.rec_title = ""
        self.rec_software = ""
        self.card_pix = None
        self.card_x = self.card_y = 0
        self.conn = None
        self.tx = self.ty = -400
        self.pulses_visible = False
        self.pulse_phase = 0
        self.cursor_visible = True
        self.cur = (self.sw / 2.0, self.sh * 0.55)
        self.start_pos = self.cur
        self.target = self.cur
        self.p1 = self.cur
        self.travel_t0 = time.time()
        self.travel_dur = 0.5
        self.state = "idle"
        self.pending_voice = ""
        self.hint_text = ""
        self.force_next = False
        self.revealed = False
        self.hud_pix = None
        self.sub_hud_pix = None
        self.status_pix = None
        self.step_times = {}
        self.t0_all = time.time()
        self.t0_step = time.time()

        self.refresh_status()

        if record:
            self.script_path = None
            self.script_id = None
            self.script = None
            self.steps = []
            self.session_no = 0
            self.mode = 0
            self.idx = 0
            self.rec_title = (info or {}).get("title", "未命名剧本")
            self.rec_software = (info or {}).get("software", "")
            self.state = "rec"
            self.cur = (self.sw / 2.0, self.sh * 0.5)
            self._update_rec_hud()
        else:
            self.script_path = script_path
            self.script_id = os.path.basename(script_path)
            self.script = load_script(script_path)
            self.steps = self.script.get("steps", [])
            self.session_no = int(load_progress().get(self.script_id, {}).get("sessions", 0))
            self.mode = min(self.session_no, 2)
            self.idx = 0
            if not self.steps:
                self.finished = True
                self._show_message_card("这个剧本还没有步骤", "用「录制新剧本」或直接在 scripts 文件夹里补上 steps。")
                self.set_status_pix("F12 返回主菜单")
            else:
                self.t0_step = time.time()
                self.show_step(self.steps[0])

        self.show()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(33)

    # ---------------- 贴图 ----------------
    def set_hud(self, text=None, warn=False):
        if not text:
            self.hud_pix = None
        else:
            border = (248, 113, 113, 220) if warn else (51, 65, 85, 220)
            fg = (248, 250, 252) if warn else (148, 163, 184)
            self.hud_pix, _, _ = pill_pix(text, size=10, pad_x=10, pad_y=5, fg=fg, border=border,
                                          border_w=1.5 if warn else 1)
        self.update()

    def set_sub_hud(self, text=None):
        if not text:
            self.sub_hud_pix = None
        else:
            self.sub_hud_pix, _, _ = pill_pix(text, size=11, pad_x=12, pad_y=5,
                                              fg=(125, 211, 252), border=(30, 64, 100, 220), border_w=1)
        self.update()

    def set_status_pix(self, text):
        self.status_pix, _, _ = pill_pix(text, size=11, pad_x=14, pad_y=6, fg=(203, 213, 225),
                                         border=(51, 65, 85, 220), border_w=1)
        self.update()

    def refresh_status(self):
        if self.record:
            txt = "F6 采集一步    ·    F7 撤销上一步    ·    F12 保存并完成"
        else:
            voice = "开" if self.speaker.enabled else "关"
            txt = ("F8 下一步   ·   F7 上一步   ·   F9 重听/提示   ·   F10 隐藏   ·   "
                   "F11 语音:%s   ·   F12 退出" % voice)
        self.set_status_pix(txt)

    # ---------------- 绘制 ----------------
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        if self.hidden:
            p.drawPixmap((self.sw - self.restore_pix.width()) // 2, 12, self.restore_pix)
            return

        if self.pulses_visible and self.pulse_pix and not self.finished:
            n = len(self.pulse_pix)
            for i in range(3):
                pm = self.pulse_pix[(self.pulse_phase + i * n // 3) % n]
                p.drawPixmap(int(self.tx - pm.width() / 2), int(self.ty - pm.height() / 2), pm)

        if self.conn:
            sx, sy, tx, ty = self.conn
            pen = QPen(QColor(34, 211, 238, 235), 2.0, Qt.DashLine)
            pen.setDashPattern([3, 2.5])
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawLine(int(sx), int(sy), int(tx), int(ty))
            ang = math.atan2(ty - sy, tx - sx)
            L = 14.0
            a1 = ang + math.radians(152)
            a2 = ang - math.radians(152)
            poly = QPolygonF([QPointF(tx, ty),
                              QPointF(tx + L * math.cos(a1), ty + L * math.sin(a1)),
                              QPointF(tx + L * math.cos(a2), ty + L * math.sin(a2))])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(34, 211, 238, 240))
            p.drawPolygon(poly)

        if self.card_pix is not None:
            p.drawPixmap(self.card_x, self.card_y, self.card_pix)

        if self.cursor_visible:
            p.drawPixmap(int(self.cur[0] - self.hx), int(self.cur[1] - self.hy), self.cursor_pix)

        p.drawPixmap(14, 12, self.brand_pix)
        if self.hud_pix is not None:
            p.drawPixmap((self.sw - self.hud_pix.width()) // 2, 12, self.hud_pix)
        if self.sub_hud_pix is not None:
            p.drawPixmap((self.sw - self.sub_hud_pix.width()) // 2, 12 + self.hud_pix.height() + 6
                         if self.hud_pix else 62, self.sub_hud_pix)
        if self.status_pix is not None:
            p.drawPixmap((self.sw - self.status_pix.width()) // 2,
                         self.sh - 10 - self.status_pix.height(), self.status_pix)

    # ---------------- 动画 ----------------
    def start_travel(self, target):
        self.start_pos = self.cur
        self.target = target
        self.travel_t0 = time.time()
        dist = math.hypot(target[0] - self.start_pos[0], target[1] - self.start_pos[1])
        self.travel_dur = max(0.45, min(0.9, dist / 1800.0))
        self.p1 = ((self.start_pos[0] + target[0]) / 2.0,
                   (self.start_pos[1] + target[1]) / 2.0 - min(140.0, 0.25 * dist + 40.0))
        self.state = "travel"
        self.pulses_visible = False
        self.update()

    def tick(self):
        if self.closed:
            return
        now = time.time()
        if self.state == "travel":
            t = min(1.0, (now - self.travel_t0) / self.travel_dur)
            e = t * t * (3 - 2 * t)
            x = ((1 - e) ** 2 * self.start_pos[0] + 2 * (1 - e) * e * self.p1[0]
                 + e ** 2 * self.target[0])
            y = ((1 - e) ** 2 * self.start_pos[1] + 2 * (1 - e) * e * self.p1[1]
                 + e ** 2 * self.target[1])
            self.cur = (x, y)
            if t >= 1.0:
                self.state = "idle"
                self.cur = self.target
                self.pulses_visible = True
                if self.pending_voice:
                    v = self.pending_voice
                    self.pending_voice = ""
                    self.speaker.say(v)
            self.update()
        elif self.state in ("idle", "rec") and self.pulses_visible and not self.finished:
            self.pulse_phase = (self.pulse_phase + 1) % len(self.pulse_pix)
            self.update()

    # ---------------- 带练流程 ----------------
    def mode_name(self):
        name = self.MODE_NAMES.get(self.mode, "手把手")
        if self.revealed and self.mode == 2:
            name += "（已揭示提示）"
        return name

    def build_spec(self, step):
        mode = 0 if self.revealed else self.mode
        chips = []
        if step.get("en"):
            chips.append("英文 · " + str(step["en"]))
        if step.get("command"):
            chips.append("命令 · " + str(step["command"]))
        if step.get("locate"):
            chips.append("自动定位 · " + str(step["locate"].get("menu_path")
                       or step["locate"].get("text") or step["locate"].get("template") or "视觉"))
        n = len(self.steps)
        return {
            "num": str(self.idx + 1),
            "count": "%d / %d" % (self.idx + 1, n),
            "title": step.get("title", "步骤 %d" % (self.idx + 1)),
            "action": step.get("action", ""),
            "why": step.get("why", ""),
            "chips": chips,
            "hint": self.hint_text,
            "mode": mode,
            "footer": "F8 下一步   ·   F9 重听   ·   F7 上一步",
        }

    def voice_text(self, step, full=False):
        title = step.get("title", "")
        action = step.get("action", "")
        why = step.get("why", "")
        if self.mode == 2 and not self.revealed and not full:
            return ""
        if self.mode == 1 and not self.revealed and not full:
            return "下一步，" + title
        if step.get("voice") and not full:
            return step["voice"]
        txt = title
        if action:
            txt += "。" + action
        if full and why:
            txt += "。" + why
        return txt

    def _locate_step(self, step):
        """步骤写了 locate 且没有坐标时：截屏自动找目标。

        优先检测菜单树蓝色高亮条（ANSYS 式选中项），失败再按
        query_candidates 逐级回溯菜单路径用 OCR 找文字，并用
        "离上一步近"的启发在重复命中里挑。返回 (x, y, 提示文字)。
        """
        if "x" in step or "rx" in step:
            return None
        cached = step.get("_located")
        if cached:
            return cached[0], cached[1], cached[2]
        if V is None:
            return None
        loc = step.get("locate") or {}
        ltype = loc.get("type", "menu")
        try:
            img = ImageGrab.grab()
            target = None
            notice = ""
            if ltype == "dialog":
                title = loc.get("title") or loc.get("text") or ""
                target = V.find_dialog(img, title=title)
                notice = "已自动定位到对话框" + ("「%s」" % title if title else "区域")
            elif ltype == "template":
                target = V.match_template(img, loc.get("template", ""))
                notice = "已自动定位到图标模板"
            else:
                target = V.find_highlight(img, region=(10, 60, 360, img.height))
                notice = "已自动定位到菜单高亮项"
                if target is None:
                    path = loc.get("menu_path") or loc.get("text") or ""
                    hits = []
                    for cand in V.query_candidates(path):
                        hits += V.find_text(img, cand)
                    prev = getattr(self, "prev_target", None)
                    best = V.pick(hits, prev=prev)
                    if best:
                        target, notice = best, "已自动定位到「%s」" % str(best["text"])[:20]
            if target:
                x, y = int(round(target["center"][0])), int(round(target["center"][1]))
                step["_located"] = (x, y, notice)
                return x, y, notice
        except Exception:
            traceback.print_exc()
        step["_located"] = None
        return None

    def show_step(self, step, travel=True, retalk=True):
        if travel:
            self.revealed = False
        tx, ty = resolve_target(step, self.sw, self.sh)
        notice = None
        if step.get("locate") and "x" not in step and "rx" not in step:
            found = self._locate_step(step)
            if found:
                tx, ty, notice = found
            else:
                notice = "自动定位失败：没找到目标，请把目标软件窗口摆好后按 F9 重试"
        self.prev_target = (tx, ty)
        self.tx, self.ty = tx, ty

        img, cw, ch = R.render_card(self.build_spec(step), raw=True)
        self.card_pix = to_pixmap(img)

        gap = 56
        cx = tx + gap if tx <= self.sw * 0.60 else tx - gap - cw
        cx = max(16, min(self.sw - cw - 16, cx))
        cy = max(16, min(self.sh - ch - 16, ty - ch // 2))
        sx = cx if cx > tx else cx + cw
        sy = min(max(ty, cy + 30), cy + ch - 30)
        self.card_x, self.card_y = cx, cy
        self.conn = (sx, sy, tx, ty)
        self.cursor_visible = True

        self.set_hud("第 %d / %d 步   ·   第 %d 遍   ·   %s"
                     % (self.idx + 1, len(self.steps), self.session_no + 1, self.mode_name()))
        self.set_sub_hud(notice)

        if travel:
            self.start_travel((tx, ty))
            self.pending_voice = self.voice_text(step) if retalk else ""
        else:
            self.cur = (tx, ty)
            if self.state == "travel":
                self.state = "idle"
            self.pulses_visible = True
            if retalk:
                self.speaker.say(self.voice_text(step, full=bool(self.revealed)))
        self.update()

    def pixel_check(self, chk):
        """可选：目标点颜色是否变成期望值 → “教练会检查你做对没”"""
        try:
            x, y = resolve_target(chk, self.sw, self.sh)
            im = ImageGrab.grab(bbox=(x - 4, y - 4, x + 5, y + 5)).convert("RGB")
            r, g, b = im.resize((1, 1)).getpixel((0, 0))
            col = str(chk.get("color", "#ffffff")).lstrip("#")
            er, eg, eb = int(col[0:2], 16), int(col[2:4], 16), int(col[4:6], 16)
            tol = int(chk.get("tol", 42))
            return max(abs(r - er), abs(g - eg), abs(b - eb)) <= tol
        except Exception:
            return True

    def next_step(self):
        if self.finished or self.idx >= len(self.steps):
            return
        step = self.steps[self.idx]
        chk = step.get("check")
        if chk and not self.force_next:
            if not self.pixel_check(chk):
                self.hint_text = chk.get("fail_hint") or "目标位置好像还没变化，这一步可能还没做到位？"
                self.force_next = True
                self.show_step(step, travel=False, retalk=False)
                self.speaker.say(self.hint_text)
                return
        self.step_times[self.idx] = time.time() - self.t0_step
        self.hint_text = ""
        self.force_next = False
        self.idx += 1
        if self.idx >= len(self.steps):
            self.finale()
            return
        self.t0_step = time.time()
        self.show_step(self.steps[self.idx])

    def prev_step(self):
        if self.finished:
            return
        if self.idx > 0:
            self.idx -= 1
            self.hint_text = ""
            self.force_next = False
            self.show_step(self.steps[self.idx])
            self.t0_step = time.time()

    def replay_hint(self):
        if self.finished or self.idx >= len(self.steps):
            return
        step = self.steps[self.idx]
        if self.mode >= 2 and not self.revealed:
            self.revealed = True
            self.show_step(step, travel=False, retalk=False)
            self.speaker.say(self.voice_text(step, full=True))
        elif self.hint_text:
            self.speaker.say(self.hint_text)
        else:
            self.speaker.say(self.voice_text(step, full=True))

    def toggle_hidden(self):
        self.hidden = not self.hidden
        self.update()

    def toggle_voice(self):
        self.speaker.enabled = not self.speaker.enabled
        if not self.speaker.enabled:
            self.speaker.stop()
        self.refresh_status()

    def finale(self):
        self.finished = True
        dur = time.time() - self.t0_all
        prog = load_progress()
        rec = prog.setdefault(self.script_id, {})
        rec["sessions"] = int(rec.get("sessions", 0)) + 1
        rec["last"] = time.strftime("%Y-%m-%d %H:%M")
        rec["last_seconds"] = round(dur, 1)
        save_json(PROGRESS_FILE, prog)

        done = rec["sessions"]
        if done == 1:
            nxt = "下次再练会进入「只提醒」模式：只告诉你做什么，不再解释为什么。"
        elif done == 2:
            nxt = "下次再练会进入「考核」模式：只出题，卡住了按 F9 才给提示。"
        else:
            nxt = "你已经第 %d 遍独立完成，这套操作可以算过关了。" % done

        self._show_message_card("完成！这套流程练完一遍",
                                "用时 %s  ·  共 %d 步" % (fmt_time(dur), len(self.steps)),
                                nxt, num="✓", count="完成", hud="本次练习已记录")
        self.set_status_pix("F12 返回主菜单")
        self.speaker.say("完成，用时" + fmt_time(dur))

    def _show_message_card(self, title, action, why="", num="✓", count="", hud="", chips=None):
        self.conn = None
        self.pulses_visible = False
        self.cursor_visible = False
        self.set_sub_hud(None)
        if hud:
            self.set_hud(hud)
        else:
            self.set_hud(None)
        spec = {"num": num, "count": count, "title": title, "action": action, "why": why,
                "chips": chips or [], "footer": "", "mode": 0}
        img, cw, ch = R.render_card(spec, raw=True)
        self.card_pix = to_pixmap(img)
        self.card_x = (self.sw - cw) // 2
        self.card_y = (self.sh - ch) // 2 - 20
        self.update()

    # ---------------- 录制流程 ----------------
    def _update_rec_hud(self):
        txt = ("● 录制中：%s    |    F6 在鼠标位置采集一步    |    F5 自动定位（OCR）    |    "
               "F7 撤销    |    F12 保存完成" % self.rec_title)
        self.set_hud(txt, warn=True)
        self.set_sub_hud("已采集 %d 步" % len(self.rec_steps))

    def _locate_text_at(self, px, py):
        """OCR 光标附近小区域，返回包含光标点的文字行（用于录制自动回填 locate）。"""
        if V is None:
            return None
        try:
            x0, y0 = max(0, px - 260), max(0, py - 40)
            img = ImageGrab.grab(bbox=(x0, y0, px + 260, py + 40))
            for L in V.ocr_lines(img):
                bx0, by0, bx1, by1 = L["bbox"]
                if bx0 - x0 <= px <= bx1 - x0 and by0 - y0 <= py <= by1 - y0:
                    t = str(L["text"]).strip()
                    if len(t) >= 2:
                        return t
        except Exception:
            pass
        return None

    def open_step_form(self, px=None, py=None, pref_title=None, locate=None):
        if self.rec_form_open or self.finished:
            return
        if px is None or py is None:
            px, py = cursor_pos()
        px = max(0, min(self.sw - 1, px))
        py = max(0, min(self.sh - 1, py))
        self.cur = (px, py)
        self.tx, self.ty = px, py
        self.pulses_visible = True
        self.update()
        self.rec_form_open = True
        try:
            dlg = StepDialog(px, py, len(self.rec_steps) + 1, pref_title=pref_title)
            ok = dlg.exec()
            data = dlg.values() if ok else None
        except Exception:
            traceback.print_exc()
            data = None
        self.rec_form_open = False
        if data is None:
            return
        step = {"x": int(px), "y": int(py),
                "title": data.get("title") or ("步骤 %d" % (len(self.rec_steps) + 1))}
        for k in ("action", "why", "en", "command"):
            if data.get(k):
                step[k] = data[k]
        # 自动回填 locate：F5 点选的条目直接带过来；F6 手动采集则 OCR 光标处文字，
        # 存成 {"text": ...} 当后备——以后换分辨率/窗口移动时仍能自动找到目标
        if locate:
            step["locate"] = locate
        else:
            t = self._locate_text_at(px, py)
            if t:
                step["locate"] = {"text": t}
        self.rec_steps.append(step)
        self._update_rec_hud()

    def open_ocr_form(self):
        """F5：截屏 → OCR 列出屏幕文字（高亮条检测置顶、其余按离鼠标远近排序）
        → 点选一条自动填坐标，并把该文字写进 locate 字段。"""
        if self.rec_form_open or self.finished:
            return
        if V is None:
            self.set_sub_hud("缺少视觉模块（winocr / opencv 未安装），F5 不可用")
            return
        self.rec_form_open = True
        picked = None
        try:
            img = ImageGrab.grab()
            highlight = V.find_highlight(img, region=(10, 60, 360, img.height))
            entries = V.ocr_lines(img)
            mx, my = cursor_pos()  # 按 F5 时鼠标一般就在目标附近，距离近的排前面
            entries.sort(key=lambda e: ((e["center"][0] - mx) ** 2 + (e["center"][1] - my) ** 2) ** 0.5)
            dlg = OcrPickDialog(entries, highlight=highlight)
            ok = dlg.exec()
            picked = dlg.picked() if ok else None
        except Exception:
            traceback.print_exc()
            picked = None
        self.rec_form_open = False
        if picked is None:
            return
        px = int(round(picked["center"][0]))
        py = int(round(picked["center"][1]))
        pref = (str(picked.get("text") or "")[:12]) if picked.get("kind") == "text" else None
        if picked.get("kind") == "highlight":
            locate = {"type": "menu", "highlight": True}
        else:
            locate = {"type": "text", "text": str(picked.get("text") or "")[:60]}
        self.open_step_form(px, py, pref_title=pref, locate=locate)

    def record_undo(self):
        if self.rec_form_open:
            return
        if self.rec_steps:
            self.rec_steps.pop()
            self._update_rec_hud()

    def finish_record(self):
        if self.rec_form_open:
            return
        if not self.rec_steps:
            self.speaker.say("还没有采集步骤")
            return
        safe = re.sub(r'[\\/:*?"<>|\s]+', "_", self.rec_title).strip("_") or "新剧本"
        fn = safe + ".json"
        i = 2
        while os.path.exists(os.path.join(SCRIPTS_DIR, fn)):
            fn = "%s_%d.json" % (safe, i)
            i += 1
        data = {"title": self.rec_title, "software": self.rec_software,
                "description": "由小鼠标录制模式创建", "steps": self.rec_steps}
        save_json(os.path.join(SCRIPTS_DIR, fn), data)
        self.finished = True
        self._show_message_card("已保存剧本", fn,
                                "共 %d 步。回到主菜单就能选它开始带练。" % len(self.rec_steps),
                                hud="录制完成 · 已保存")
        self.set_status_pix("F12 返回主菜单")

    # ---------------- 按键 ----------------
    def on_key(self, name):
        if self.record:
            if self.rec_form_open:
                return
            if self.finished:
                if name == "F12":
                    self.close_overlay()
                return
            if name == "F6":
                self.open_step_form()
            elif name == "F5":
                self.open_ocr_form()
            elif name == "F7":
                self.record_undo()
            elif name == "F10":
                self.toggle_hidden()
            elif name == "F12":
                self.finish_record()
            return

        if self.finished:
            if name == "F12":
                self.close_overlay()
            return
        if name == "F8":
            self.next_step()
        elif name == "F7":
            self.prev_step()
        elif name == "F9":
            self.replay_hint()
        elif name == "F10":
            self.toggle_hidden()
        elif name == "F11":
            self.toggle_voice()
        elif name == "F12":
            self.close_overlay()

    def close_overlay(self):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        self.speaker.stop()
        self.hide()
        self.ctrl.on_overlay_closed()
        self.deleteLater()


# ----------------------------------------------------------------------------
# 控制器
# ----------------------------------------------------------------------------
class Controller:
    def __init__(self, auto_run=None, auto_record=None):
        self.speaker = Speaker()
        self.overlay = None
        self._prev = {}
        self.launcher = Launcher(self)
        self.launcher.show()
        self.launcher.raise_()
        self.launcher.activateWindow()
        self.kt = QTimer()
        self.kt.timeout.connect(self.poll_keys)
        self.kt.start(30)
        if auto_run:
            QTimer.singleShot(250, lambda: self.start_path(auto_run))
        if auto_record:
            QTimer.singleShot(250, lambda: (self.launcher.hide(),
                                            self._open(None, True, auto_record)))

    def start_path(self, path):
        if self.overlay is not None:
            return
        self.launcher.hide()
        self._open(path, False, None)

    def start_record(self):
        if self.overlay is not None:
            return
        dlg = AskRecordDialog()
        if dlg.exec() != QDialog.Accepted:
            return
        info = dlg.values()
        if not info.get("title"):
            return
        self.launcher.hide()
        self._open(None, True, info)

    def start_prompt(self):
        if self.overlay is not None:
            return
        dlg = PromptDialog()
        if dlg.exec() != QDialog.Accepted or not dlg.saved_path:
            return
        self.launcher.set_status("已保存 AI 剧本：%s" % os.path.basename(dlg.saved_path))
        self.start_path(dlg.saved_path)

    def _open(self, path, record, info):
        try:
            self.overlay = Overlay(self, path, record=record, info=info)
        except Exception as e:
            traceback.print_exc()
            self.overlay = None
            self.launcher.show()
            self.launcher.set_status("打开失败：%s" % e)

    def on_overlay_closed(self):
        self.overlay = None
        self.launcher.refresh()
        self.launcher.show()
        self.launcher.raise_()
        self.launcher.activateWindow()
        self.launcher.set_status("回到主菜单。可以再选一个剧本，或录制你自己的。")

    def poll_keys(self):
        if self.overlay is not None and not self.overlay.closed:
            for name, vk in VK.items():
                down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                if down and not self._prev.get(name):
                    try:
                        self.overlay.on_key(name)
                    except Exception as e:
                        print("[key error]", name, e)
                self._prev[name] = down
        else:
            for name, vk in VK.items():
                self._prev[name] = bool(user32.GetAsyncKeyState(vk) & 0x8000)


APP_QSS = """
QWidget { background-color: #0B1220; color: #F8FAFC;
          font-family: "Microsoft YaHei UI", "Microsoft YaHei"; font-size: 13px; }
QLabel { background: transparent; color: #CBD5E1; }
QLabel#h1 { font-size: 27px; font-weight: 700; color: #F8FAFC; }
QLabel#h1s { font-size: 19px; font-weight: 700; color: #F8FAFC; }
QLabel#sub { color: #22D3EE; font-size: 13px; }
QLabel#hint { color: #94A3B8; font-size: 13px; }
QLabel#small { color: #64748B; font-size: 12px; }
QListWidget { background-color: #0F172A; border: 1px solid #1E293B; border-radius: 8px;
              font-size: 15px; padding: 4px; outline: 0; }
QListWidget::item { padding: 9px 6px; border-radius: 6px; color: #E2E8F0; }
QListWidget::item:selected { background-color: #155E75; color: #F8FAFC; }
QListWidget::item:hover { background-color: #1E293B; }
QPushButton { background-color: #0F172A; color: #F8FAFC; border: 1px solid #334155;
              border-radius: 8px; padding: 10px 14px; font-size: 15px; }
QPushButton:hover { background-color: #1E293B; }
QPushButton#primary { background-color: #22D3EE; color: #06303B; font-weight: 700; border: none; }
QPushButton#primary:hover { background-color: #67E8F9; }
QPushButton#link { background: transparent; border: none; color: #94A3B8; font-size: 12px;
                   padding: 3px 6px; }
QPushButton#link:hover { color: #F8FAFC; }
QLineEdit { background-color: #0F172A; border: 1px solid #334155; border-radius: 6px;
            padding: 7px 9px; font-size: 14px; color: #F8FAFC; selection-background-color: #155E75; }
QLineEdit:focus { border: 1px solid #22D3EE; }
QPlainTextEdit { background-color: #0F172A; border: 1px solid #334155; border-radius: 6px;
                 padding: 6px 8px; font-size: 13px; color: #F8FAFC; selection-background-color: #155E75; }
QPlainTextEdit:focus { border: 1px solid #22D3EE; }
"""


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(APP_QSS)
    app.setQuitOnLastWindowClosed(False)  # 对话框关闭时不要顺手把整个程序退掉
    path = None
    rec_info = None
    args = sys.argv[1:]
    if args and args[0] == "record":
        rec_info = {"title": args[1] if len(args) > 1 else "未命名剧本",
                    "software": args[2] if len(args) > 2 else ""}
    elif args and args[-1].lower().endswith(".json") and os.path.exists(args[-1]):
        path = os.path.abspath(args[-1])
    ctrl = Controller(auto_run=path, auto_record=rec_info)
    rc = app.exec()
    try:
        ctrl.speaker.stop()
    except Exception:
        pass
    sys.exit(rc)


if __name__ == "__main__":
    main()