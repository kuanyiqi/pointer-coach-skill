# -*- coding: utf-8 -*-
"""
PointerCoach 回归测试（发版前必跑）
==================================
覆盖三块：
  A. 81 步 ANSYS 数据集：每步 step.json 转成标注卡 spec，渲染卡片不崩且产出有效图
  B. 剧本库：scripts/ 下所有 *.json 可解析、steps 非空、必填字段齐全
  C. 视觉模块冒烟：高亮条检测 / 文字查找 / 对话框定位 各验证一例
用法：python run_tests.py   （全部通过退出码 0，有失败退出码 1）
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_SCRIPTS = r"C:\Users\qimea\AppData\Local\Doubao\User Data\Default\.doubao\agent_mode\workspace\.user_skills\pointer-coach\scripts"
DATASET = r"C:\Users\qimea\Doubao\chats\2026-12-20\new-chat\dataset"
sys.path.insert(0, SKILL_SCRIPTS)

import render as R
import vision_locate as V
from PIL import Image

fail = 0
count = 0


def check(name, cond, extra=""):
    global fail, count
    count += 1
    mark = "PASS" if cond else "FAIL"
    if not cond:
        fail += 1
    print("[%s] %s %s" % (mark, name, extra))


# ---------------- A. 81 步数据集 → 渲染卡片 ----------------
print("A. 81 步数据集渲染卡片…")
experiments = ["wing_modal", "rivet", "coupling", "pin_contact", "cool_tube"]
n_steps = 0
for exp in experiments:
    base = os.path.join(DATASET, exp)
    for name in sorted(os.listdir(base)):
        d = os.path.join(base, name)
        if not os.path.isdir(d) or not name.startswith("step_"):
            continue
        m = json.load(open(os.path.join(d, "step.json"), encoding="utf-8"))
        spec = {
            "num": str(m.get("order", 1)),
            "count": "%d / 20" % m.get("order", 1),
            "title": m.get("title", "步骤"),
            "action": m.get("action", ""),
            "why": m.get("why", ""),
            "chips": [c for c in
                      (("英文 · " + m["en"]) if m.get("en") else "",
                       ("命令 · " + m["command"]) if m.get("command") else "") if c],
            "hint": "",
            "mode": 0,
            "footer": "F8 下一步   ·   F9 重听   ·   F7 上一步",
        }
        try:
            img, w, h = R.render_card(spec, raw=True)
            ok = isinstance(img, Image.Image) and img.size[0] > 100 and img.size[1] > 100
        except Exception as e:
            ok, img = False, None
            check("%s 渲染" % m["id"], False, str(e))
            continue
        n_steps += 1
        check("%s 渲染" % m["id"], ok, "尺寸 %s" % (img.size,))
check("A 小计：%d 步全部渲染通过" % n_steps, n_steps == 81, "")

# ---------------- B. 剧本库 JSON 校验 ----------------
print("B. scripts/ 剧本 JSON 校验…")
n_scripts = 0
for fn in sorted(os.listdir(SKILL_SCRIPTS)):
    if not fn.endswith(".json") or fn.startswith("progress"):
        continue
    p = os.path.join(SKILL_SCRIPTS, fn)
    try:
        data = json.load(open(p, encoding="utf-8"))
        ok = (isinstance(data, dict) and data.get("title")
              and isinstance(data.get("steps"), list) and data["steps"])
        for s in data["steps"]:
            if not s.get("title") or not s.get("action"):
                ok = False
                break
    except Exception as e:
        ok = False
        check("剧本 %s" % fn, False, str(e))
        continue
    n_scripts += 1
    check("剧本 %s" % fn, ok, "%d 步" % len(data["steps"]))
check("B 小计：%d 个剧本全部校验通过" % n_scripts, n_scripts >= 3, "")

# ---------------- C. 视觉模块冒烟 ----------------
print("C. 视觉模块冒烟…")
img = Image.open(os.path.join(DATASET, "rivet", "step_01", "screenshot.png"))
hl = V.find_highlight(img, region=(10, 60, 360, 1040))
check("高亮条检测 rivet/step_01", hl is not None and abs(hl["center"][0] - 141) < 40
      and abs(hl["center"][1] - 305) < 40, "center=%s" % str(hl["center"] if hl else None))
hits = V.find_text(img, "Add/Edit/Delete")
check("OCR 找文字 Add/Edit/Delete", len(hits) > 0,
      "top1=%s" % str(hits[0]["line"] if hits else None))
img3 = Image.open(os.path.join(DATASET, "wing_modal", "step_03", "screenshot.png"))
dlg = V.find_dialog(img3, title="SET, LIST")
label = [224, 348, 1920, 828]
in_label = dlg and label[0] <= dlg["center"][0] <= label[2] and label[1] <= dlg["center"][1] <= label[3]
check("对话框定位 wing_modal/step_03", in_label, "center=%s" % str(dlg["center"] if dlg else None))

print("\n===== 回归测试：%d 项，失败 %d 项 =====" % (count, fail))
sys.exit(1 if fail else 0)
