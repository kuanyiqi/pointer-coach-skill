# -*- coding: utf-8 -*-
"""
小鼠标 PointerCoach · 视觉定位模块 v0.3.1（M2 里程碑「自动找坐标」）
==================================================================
把「找按钮坐标」这件事从手动 F6 变成自动：
  - ocr()         用 Windows 自带 OCR（本地离线、免费）识别全屏文字，返回文字+像素框
  - find_text()   按文字找目标（菜单名/按钮名），支持精确/包含/单词集合匹配，给分数排序
  - match_template() 纯 numpy 模板匹配找图标按钮（给一张按钮小图即可，无需 OpenCV）
  - capture()     PIL 全屏截图（物理像素）
  - to_rx_ry()    像素 → 0~1 相对坐标（换分辨率也能用）

依赖（可选，缺哪块哪块功能降级，不影响主程序运行）：
  pillow + numpy + winocr（Windows 10/11 自带 OCR）
v0.3.1：模板匹配改为纯 numpy 实现，去掉 opencv 依赖，exe 包体 -130MB。
"""
import os
import re

from PIL import Image, ImageGrab

try:
    import winocr
    _HAS_OCR = True
except Exception:  # 没有 winocr 时 OCR 功能禁用，模板匹配仍可用
    winocr = None
    _HAS_OCR = False

try:
    import numpy as np
    _HAS_NP = True
except Exception:
    np = None
    _HAS_NP = False

FULL_SCREEN = (1920, 1040)


# ----------------------------------------------------------------------------
# 截图
# ----------------------------------------------------------------------------
def capture():
    """全屏截图（物理像素 PIL Image）。"""
    return ImageGrab.grab()


# ----------------------------------------------------------------------------
# OCR（Windows 自带，离线免费）
# ----------------------------------------------------------------------------
def _iter_words(result):
    for ln in result.get("lines", []):
        line_text = (ln.get("text") or "").strip()
        for w in ln.get("words", []):
            br = w.get("bounding_rect") or {}
            try:
                x, y = float(br.get("x", 0)), float(br.get("y", 0))
                ww, wh = float(br.get("width", 0)), float(br.get("height", 0))
            except (TypeError, ValueError):
                continue
            if ww <= 0 or wh <= 0:
                continue
            yield {
                "text": (w.get("text") or "").strip(),
                "line": line_text,
                "bbox": [x, y, x + ww, y + wh],
                "center": ((x + x + ww) / 2.0, (y + y + wh) / 2.0),
            }


def ocr(img, lang="en"):
    """OCR 一张 PIL 图 → [{text, line, bbox, center}]（词级），按从上到下、从左到右排序。"""
    if not _HAS_OCR:
        raise RuntimeError("缺少 winocr，请先执行: python -m pip install winocr")
    result = winocr.recognize_pil_sync(img, lang)
    items = list(_iter_words(result))
    items.sort(key=lambda it: (round(it["bbox"][1] / 12.0), it["bbox"][0]))
    return items


def ocr_lines(img, lang="en"):
    """OCR → 按行聚合：每行一个字词并集框（适合定位整条菜单项文字）。

    返回 [{text, bbox, center, words}]，bbox 为该行所有词的并集。
    """
    items = ocr(img, lang)
    by_line, order = {}, []
    for it in items:
        key = it["line"]
        if key not in by_line:
            by_line[key] = {"text": key, "bbox": list(it["bbox"]), "words": [it]}
            order.append(key)
        else:
            L = by_line[key]
            L["bbox"][0] = min(L["bbox"][0], it["bbox"][0])
            L["bbox"][1] = min(L["bbox"][1], it["bbox"][1])
            L["bbox"][2] = max(L["bbox"][2], it["bbox"][2])
            L["bbox"][3] = max(L["bbox"][3], it["bbox"][3])
            L["words"].append(it)
    out = []
    for key in order:
        L = by_line[key]
        x0, y0, x1, y1 = L["bbox"]
        L["center"] = ((x0 + x1) / 2.0, (y0 + y1) / 2.0)
        out.append(L)
    return out


def _norm(s):
    """压平所有空白/符号，只留小写字母数字与汉字 → 对 OCR 的多空格/断字噪声免疫。"""
    s = re.sub(r"[\s·•—\-_/\\]+", "", str(s)).lower()
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", s)


def _match_lines(lines, text, top=8):
    """在一组行里匹配一个查询（find_text 与 find_texts 共用的核心）。"""
    if not text or not str(text).strip():
        return []
    query = _norm(text)
    qwords = [_norm(w) for w in str(text).split() if len(_norm(w)) >= 3]
    hits = []
    for L in lines:
        l = _norm(L["text"])
        score = None
        box = None
        if query and query == l:
            score = 95
        elif query and query in l:
            score = 85
        elif qwords and all(w in l for w in qwords):
            score = 60
        if score is None and len(query) >= 2:
            for w in L["words"]:  # 词级兜底
                t = _norm(w["text"])
                if query == t:
                    score, box = 100, w["bbox"]
                    break
                if query and query in t:
                    score, box = 80, w["bbox"]
                    break
        if score is None:
            continue
        if box is None:
            box = L["bbox"]
        x0, y0, x1, y1 = box
        hits.append({
            "text": L["text"],
            "line": L["text"],
            "bbox": [float(v) for v in box],
            "center": ((x0 + x1) / 2.0, (y0 + y1) / 2.0),
            "score": score,
        })
    hits.sort(key=lambda h: (-h["score"], h["bbox"][1], h["bbox"][0]))
    return hits[:top]


def find_text(img, text, lang="en", top=8):
    """在图上找指定文字，返回命中列表（按分数从高到低，最多 top 条）。

    优先按整行匹配（命中框 = 该行所有词并集，适合指菜单项）；
    行匹配失败再退回词级匹配（命中框 = 单个词）。
    分数：100=词精确，95=整行精确，85=压平后出现在整行，80=词包含，
          60=查询各单词（≥3 字符）全部出现在同一行。
    找不到返回 []。每个命中含 text/line/bbox/center/score。
    """
    return _match_lines(ocr_lines(img, lang), text, top=top)


def find_texts(img, texts, lang="en", top=8):
    """一次 OCR 匹配多个查询（避免每个查询都重跑一遍 OCR）。

    返回 {查询原文: 命中列表}；想一次匹配 query_candidates 的多个候选时用它。
    """
    lines = ocr_lines(img, lang)
    return {t: _match_lines(lines, t, top=top) for t in texts}


# ----------------------------------------------------------------------------
# 模板匹配（纯 numpy 实现，找图标按钮；零 OpenCV 依赖 → 包体小、启动快）
# ----------------------------------------------------------------------------
def _corr2d(a, b):
    """a 与模板 b 的二维互相关（FFT），返回与 a 同形状；b 自动零填充。"""
    fa = np.fft.rfft2(a)
    fb = np.fft.rfft2(b, s=a.shape)
    return np.fft.irfft2(fa * np.conj(fb), s=a.shape)


def _boxsum(a, h, w):
    """a 上所有 h×w 滑动窗口的和（积分图，O(HW)）。"""
    H, W = a.shape
    ii = np.zeros((H + 1, W + 1), dtype=np.float64)
    ii[1:, 1:] = np.cumsum(np.cumsum(a, axis=0), axis=1)
    return (ii[h:, w:] - ii[h:, :W - w + 1]
            - ii[:H - h + 1, w:] + ii[:H - h + 1, :W - w + 1])


def match_template(img, tpl_path, thresh=0.55):
    """在 img 里找模板小图 tpl_path 的位置（numpy 版 cv2.matchTemplate）。

    - 模板带透明通道（RGBA/LA）时用透明区做掩码（等价 TM_CCORR_NORMED+mask）；
    - 否则用 TM_CCOEFF_NORMED（对亮度变化稳健）。
    分数 ≥ thresh 才返回 {bbox, center, score}，否则返回 None。
    """
    if not _HAS_NP:
        raise RuntimeError("缺少 numpy，请先执行: python -m pip install numpy")
    scene = np.asarray(img.convert("L"), dtype=np.float64)
    tpl_img = Image.open(tpl_path)
    if tpl_img.mode in ("RGBA", "LA"):
        tarr = np.asarray(tpl_img)
        mask = (tarr[:, :, -1] > 0).astype(np.float64)
        tpl = np.asarray(tpl_img.convert("L"), dtype=np.float64) * mask
        if tpl.shape[0] > scene.shape[0] or tpl.shape[1] > scene.shape[1]:
            return None
        h, w = tpl.shape
        valid = (slice(0, scene.shape[0] - h + 1), slice(0, scene.shape[1] - w + 1))
        with np.errstate(all="ignore"):
            num = _corr2d(scene, tpl)[valid]
            den = np.sqrt(_corr2d(scene * scene, mask)[valid]
                          * float((tpl * tpl).sum()) + 1e-12)
            res = np.nan_to_num(num / den, nan=-1.0, posinf=-1.0, neginf=-1.0)
    else:
        tpl = np.asarray(tpl_img.convert("L"), dtype=np.float64)
        if tpl.shape[0] > scene.shape[0] or tpl.shape[1] > scene.shape[1]:
            return None
        h, w = tpl.shape
        n = float(h * w)
        t_mean = tpl.mean()
        td = tpl - t_mean
        valid = (slice(0, scene.shape[0] - h + 1), slice(0, scene.shape[1] - w + 1))
        with np.errstate(all="ignore"):
            num = _corr2d(scene, td)[valid]
            s1 = _boxsum(scene, h, w)
            s2 = _boxsum(scene * scene, h, w)
            den = np.sqrt(np.maximum(s2 - s1 * s1 / n, 0.0)
                          * float((td * td).sum()) + 1e-12)
            res = np.nan_to_num(num / den, nan=-1.0, posinf=-1.0, neginf=-1.0)
    idx = int(np.argmax(res))
    y, x = divmod(idx, res.shape[1])
    maxv = float(res[y, x])
    if maxv < thresh:
        return None
    return {
        "bbox": [float(x), float(y), float(x + w), float(y + h)],
        "center": (float(x + w / 2.0), float(y + h / 2.0)),
        "score": maxv,
    }


# ----------------------------------------------------------------------------
# 坐标换算
# ----------------------------------------------------------------------------
def to_rx_ry(center, size):
    """像素中心 + 图尺寸 → 0~1 相对坐标。"""
    w, h = size
    if not w or not h:
        return (0.0, 0.0)
    return (center[0] / float(w), center[1] / float(h))


def add_rel(hits, size):
    """给命中列表补上 rx/ry 相对坐标（原地修改并返回）。"""
    for h in hits:
        h["rx"], h["ry"] = to_rx_ry(h["center"], size)
    return hits


def locate_text_on_screen(text, lang="en", top=8, region=None):
    """截当前屏幕并找文字，返回 {"size": (w,h), "hits": [...含 rx,ry]}。"""
    img = capture()
    if region:
        img = img.crop(region)
    hits = find_text(img, text, lang=lang, top=top)
    return {"size": img.size, "hits": add_rel(hits, img.size)}


# ----------------------------------------------------------------------------
# 查询候选与命中挑选（处理"父菜单高亮、子菜单文字不可见"与重复文字）
# ----------------------------------------------------------------------------
_STOP_SEGS = {"main menu", "utility menu", "preprocessor", "solution",
              "general postproc", "post1", "post26", "prep7", "solution"
              "material models", "file", "select", "list", "plot", "plotctrls"}


def _clean_seg(seg):
    seg = re.sub(r"[（(].*?[)）]", "", str(seg))          # 去括号注释
    seg = seg.replace(" + Options", "").strip()
    return seg


def query_candidates(menu_path, limit=6):
    """把一条菜单路径拆成查询候选：从末段开始逐级回溯父段，
    每段额外补一个"最后一个词"（≥4 字符）。跳过无意义的容器段。

    例：'Material Models > Structural > Linear > Elastic > Isotropic'
      → ['Isotropic', 'Elastic', 'Linear', 'Structural', 'Material Models']
    例：'Main Menu > Preprocessor > Meshing > Mesh > Volumes > Free'
      → ['Free', 'Volumes', 'Mesh', 'Meshing']
    """
    segs = [s for s in str(menu_path).split(">")]
    cands = []
    for seg in reversed(segs):
        s = _clean_seg(seg)
        if not s:
            continue
        if s.lower() in _STOP_SEGS:
            continue
        if s not in cands:
            cands.append(s)
        words = s.split()
        if len(words) > 1 and len(words[-1]) >= 4 and words[-1] not in cands:
            cands.append(words[-1])
        if len(cands) >= limit:
            break
    return cands[:limit]


def _dist2(a, b):
    if not a or not b:
        return float("inf")
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def pick(hits, prev=None):
    """从命中列表挑一个：分数优先；同分（差 ≤15）时优先离上一步位置近的。

    带练步骤有顺序性，下一个菜单项通常就在上一个附近（同一菜单树纵向排列），
    这个启发能把重复出现的短文字（如 'By Dimensions'、'Volumes'）选对。
    """
    if not hits:
        return None
    best_score = hits[0]["score"]
    pool = [h for h in hits if h["score"] >= best_score - 15]
    if prev:
        return min(pool, key=lambda h: _dist2(h["center"], prev))
    return pool[0]


def find_dialog(img, title="", region=(300, 80, 2000, 1200), min_w=300, min_h=60):
    """定位经典工程软件里的白色对话框/面板区域。

    策略 1（推荐）：给了 title 时先 OCR 找对话框标题文字，目标点取
    "标题中心横坐标、标题底边 + 50px"——点进对话框内部但避开标题栏。
    策略 2（兜底）：检测大块近白区域（RGB 均 ≥232），取最大的一块
    （白色行带聚类），返回其并集框中心。
    返回 {bbox, center, px} 或 None。
    """
    if title and _HAS_OCR:
        hits = find_text(img, title, top=3)
        if hits:
            h = hits[0]
            x0, y0, x1, y1 = h["bbox"]
            cx, cy = (x0 + x1) / 2.0, y1 + 50.0
            return {"bbox": h["bbox"], "center": (cx, cy), "px": int((x1 - x0) * (y1 - y0)),
                    "via": "title"}
    if not _HAS_NP:
        return None
    arr = np.asarray(img.convert("RGB"), dtype=np.int16)
    h, w, _ = arr.shape
    x0r, y0r = int(region[0]), int(region[1])
    x1r = min(w, int(region[2]))
    y1r = min(h, int(region[3]))
    sub = arr[y0r:y1r, x0r:x1r]
    r, g, b = sub[..., 0], sub[..., 1], sub[..., 2]
    white = (r >= 232) & (g >= 232) & (b >= 232)
    rows = white.sum(axis=1)
    bands, y0 = [], None
    for y, cnt in enumerate(rows):
        if cnt >= min_w and y0 is None:
            y0 = y
        elif cnt < min_w and y0 is not None:
            if y - y0 >= min_h:
                bands.append((y0, y))
            y0 = None
    if y0 is not None and len(rows) - y0 >= min_h:
        bands.append((y0, len(rows)))
    best, best_area = None, 0
    for (a, b2) in bands:
        area = int(rows[a:b2].sum())
        if area > best_area:
            best_area, best = area, (a, b2)
    if best is None:
        return None
    a, b2 = best
    col = white[a:b2]
    xs = np.where(col.any(axis=0))[0]
    if len(xs) == 0:
        return None
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    x0 += x0r; x1 += x0r; a += y0r; b2 += y0r
    return {"bbox": [float(x0), float(a), float(x1), float(b2)],
            "center": ((x0 + x1) / 2.0, (a + b2) / 2.0), "px": best_area, "via": "white"}


# ----------------------------------------------------------------------------
# 菜单树高亮条检测（ANSYS 式蓝条 RGB≈(0,120,215)）
# ----------------------------------------------------------------------------
def find_highlight(img, tol=40, min_px=60, region=(10, 60, 360, 1040)):
    """检测图里 ANSYS 经典界面的蓝色高亮条（菜单树当前选中项）。

    原理：高亮条是纯色 RGB(0,120,215)，按行统计蓝色像素数量，
    把连续的行带聚成候选，取蓝色像素最多的带（主高亮），
    返回它的并集框 {bbox, center, px}。找不到返回 None。

    默认 region 只看左栏菜单树本体（x 10~360、y 60 以下），
    避开右侧绘图区彩虹云图里的蓝色。
    """
    if not _HAS_NP:
        raise RuntimeError("缺少 numpy，请先执行: python -m pip install numpy")
    arr = np.asarray(img.convert("RGB"), dtype=np.int16)
    h, w, _ = arr.shape
    off = (0, 0)
    if region:
        x0r, y0r, x1r, y1r = region
        x0r = max(0, int(x0r)); y0r = max(0, int(y0r))
        x1r = min(w, int(x1r)); y1r = min(h, int(y1r))
        sub = arr[y0r:y1r, x0r:x1r]
        off = (x0r, y0r)
    else:
        sub = arr
    r, g, b = sub[..., 0], sub[..., 1], sub[..., 2]
    mask = (np.abs(r - 0) <= tol) & (np.abs(g - 120) <= tol) & (np.abs(b - 215) <= tol)
    rows = mask.sum(axis=1)
    bands, in_band, y0 = [], False, 0
    for y, cnt in enumerate(rows):
        if cnt >= min_px and not in_band:
            y0, in_band = y, True
        elif cnt < min_px and in_band:
            bands.append((y0, y))
            in_band = False
    if in_band:
        bands.append((y0, len(rows) - 1))
    if not bands:
        return None
    best, best_cnt = None, 0
    for (a, b2) in bands:
        c = int(rows[a:b2 + 1].sum())
        if c > best_cnt:
            best_cnt, best = c, (a, b2)
    a, b2 = best
    col = mask[a:b2 + 1]
    xs = np.where(col.any(axis=0))[0]
    if len(xs) == 0:
        return None
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    x0 += off[0]; x1 += off[0]
    a += off[1]; b2 += off[1] + 1
    return {"bbox": [float(x0), float(a), float(x1), float(b2)],
            "center": ((x0 + x1) / 2.0, (a + b2) / 2.0), "px": best_cnt}
