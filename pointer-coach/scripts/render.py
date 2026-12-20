# -*- coding: utf-8 -*-
"""
小鼠标 PointerCoach · 视觉渲染模块
用 PIL 离屏绘制所有 UI（抗锯齿），压到透明色底 #010101 上，
交给 tkinter 的全屏透明覆盖层显示。透明色像素 = 屏幕上的“透明”。
"""
from PIL import Image, ImageDraw, ImageFilter, ImageFont

KEY = (1, 1, 1)  # 对应 tk 的 transparentcolor "#010101"

FONT_REG = r"C:\Windows\Fonts\msyh.ttc"
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"

CYAN = (34, 211, 238)
CYAN_SOFT = (125, 211, 252)
WHITE = (248, 250, 252)
MUTED = (148, 163, 184)
DIM = (100, 116, 139)
WARN = (248, 113, 113)
DARK = (6, 30, 42)

_fc = {}


def _font(size, bold=False):
    key = (size, bool(bold))
    if key not in _fc:
        _fc[key] = ImageFont.truetype(FONT_BOLD if bold else FONT_REG, int(size))
    return _fc[key]


def _flatten(rgba):
    """把 RGBA 压到 KEY 色底 → RGB；KEY 色像素在屏幕上就是透明。"""
    bg = Image.new("RGB", rgba.size, KEY)
    bg.paste(rgba, (0, 0), rgba)
    return bg


# --------------------------------------------------------------------------
# 标注卡（核心）
# --------------------------------------------------------------------------
def render_card(spec, ss=2, raw=False):
    """
    spec:
      num: 徽章里的字（"1" 或 "✓"）
      count: 右上角计数文本（"3 / 8"），可空
      title: 步骤标题
      action: 操作指令（大字）
      why: 为什么 / 小提示（小字）
      chips: 术语小标签列表（如 "英文 · Sketch"、"命令 · S"）
      hint: 校验未通过时的红色提示
      mode: 0 手把手 / 1 只提醒 / 2 考核
      footer: 底部一行字，空则不画
    返回: (RGB PIL.Image, 逻辑宽, 逻辑高)
    """
    S = ss
    W = 480
    pad = 22
    inner = W - 2 * pad

    mode = int(spec.get("mode", 0))
    title = str(spec.get("title", ""))
    action = str(spec.get("action", ""))
    why = str(spec.get("why", ""))
    chips = list(spec.get("chips") or [])
    hint = str(spec.get("hint", ""))
    footer = spec.get("footer", "")
    num = spec.get("num", "")
    count = spec.get("count", "")

    if mode >= 1:
        why = ""
    if mode >= 2:
        action = "试着自己做一遍，卡住了按 F9 看提示"
        chips = []

    f_title = _font(21 * S, True)
    f_num = _font(15 * S, True)
    f_cnt = _font(13 * S)
    f_act = _font(24 * S, True)
    f_why = _font(15 * S)
    f_chip = _font(13 * S)
    f_hint = _font(13 * S)
    f_foot = _font(12 * S)

    meas = ImageDraw.Draw(Image.new("RGB", (8, 8)))

    def tw(text, f):
        return meas.textlength(text, font=f) / S

    def wrap(text, f, mw):
        out = []
        for para in text.split("\n"):
            cur = ""
            for ch in para:
                if tw(cur + ch, f) <= mw or not cur:
                    cur += ch
                else:
                    out.append(cur)
                    cur = ch
            out.append(cur)
        return out

    title_lines = wrap(title, f_title, inner - 48)
    action_lines = wrap(action, f_act, inner) if action else []
    why_lines = wrap(why, f_why, inner - 14) if why else []
    hint_lines = wrap(hint, f_hint, inner) if hint else []

    # 术语 chips 排成多行
    chip_rows, row, rw = [], [], 0
    for c in chips:
        w = tw(c, f_chip) + 26
        if rw + w > inner and row:
            chip_rows.append(row)
            row, rw = [], 0
        row.append((c, w))
        rw += w + 8
    if row:
        chip_rows.append(row)

    lh_title, lh_act, lh_why, lh_hint = 31, 37, 25, 22
    header_h = max(34, len(title_lines) * lh_title)

    y = pad
    header_top = y
    y += header_h + 10
    div_y = y
    y += 16
    act_top = y if action_lines else None
    if action_lines:
        y += len(action_lines) * lh_act + 6
    why_top = y if why_lines else None
    if why_lines:
        y += len(why_lines) * lh_why + 8
    chip_top = y if chip_rows else None
    if chip_rows:
        y += len(chip_rows) * 32 + 4
    hint_top = y if hint_lines else None
    if hint_lines:
        y += len(hint_lines) * lh_hint + 4
    foot_top = y if footer else None
    if footer:
        y += 18
    H = int(y + pad)

    # 阴影 + 光晕 + 卡面
    shadow = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([4 * S, 7 * S, (W - 4) * S, (H - 3) * S], radius=16 * S, fill=(0, 0, 0, 150))
    shadow = shadow.filter(ImageFilter.GaussianBlur(5 * S))

    glow = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rounded_rectangle([4 * S, 4 * S, (W - 4) * S, (H - 4) * S], radius=16 * S,
                         outline=(34, 211, 238, 150), width=3 * S)
    glow = glow.filter(ImageFilter.GaussianBlur(4 * S))

    face = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    fd = ImageDraw.Draw(face)
    box = [4 * S, 4 * S, (W - 4) * S, (H - 4) * S]
    fd.rounded_rectangle(box, radius=16 * S, fill=(13, 22, 40, 246))
    fd.rounded_rectangle(box, radius=16 * S, outline=(34, 211, 238, 230), width=max(1, int(1.5 * S)))

    out = Image.alpha_composite(shadow, glow)
    out = Image.alpha_composite(out, face)
    d = ImageDraw.Draw(out)

    def P(v):
        return int(round(v * S))

    # 步骤徽章
    bcx, bcy, br = pad + 15, header_top + 16, 15
    if num not in ("", None):
        d.ellipse([P(bcx - br), P(bcy - br), P(bcx + br), P(bcy + br)], fill=CYAN + (255,))
        d.text((P(bcx), P(bcy - 1)), str(num), font=f_num, fill=DARK, anchor="mm")

    # 标题
    for i, line in enumerate(title_lines):
        d.text((P(pad + 42), P(header_top + i * lh_title)), line, font=f_title, fill=WHITE)

    # 计数
    if count:
        d.text((P(W - pad), P(header_top + 7)), count, font=f_cnt, fill=DIM, anchor="ra")

    # 分隔线
    d.line([P(pad), P(div_y), P(W - pad), P(div_y)], fill=(51, 65, 85, 210), width=max(1, S))

    # 操作指令
    if action_lines:
        for i, line in enumerate(action_lines):
            d.text((P(pad), P(act_top + i * lh_act)), line, font=f_act, fill=WHITE)

    # 为什么（左侧青色竖条）
    if why_lines:
        bar_h = len(why_lines) * lh_why - 6
        d.rounded_rectangle([P(pad), P(why_top + 3), P(pad + 3), P(why_top + 3 + bar_h)],
                            radius=P(1.5), fill=CYAN + (210,))
        for i, line in enumerate(why_lines):
            d.text((P(pad + 12), P(why_top + i * lh_why)), line, font=f_why, fill=MUTED)

    # 术语 chips
    if chip_rows:
        cy = chip_top
        for r in chip_rows:
            cx = pad
            for c, w in r:
                d.rounded_rectangle([P(cx), P(cy), P(cx + w), P(cy + 26)], radius=P(13),
                                    fill=(30, 41, 59, 255), outline=(51, 65, 85, 255), width=max(1, S))
                d.text((P(cx + 13), P(cy + 12)), c, font=f_chip, fill=CYAN_SOFT, anchor="lm")
                cx += w + 8
            cy += 32

    # 校验失败提示
    if hint_lines:
        for i, line in enumerate(hint_lines):
            prefix = "提示： " if i == 0 else "        "
            d.text((P(pad), P(hint_top + i * lh_hint)), prefix + line, font=f_hint, fill=WARN)

    # 底部
    if footer:
        d.text((P(W - pad), P(foot_top + 1)), footer, font=f_foot, fill=DIM, anchor="ra")
        d.text((P(pad), P(foot_top + 1)), "小鼠标 · AI 教练", font=f_foot, fill=(71, 85, 105))

    out = out.resize((W, H), Image.LANCZOS)
    return (out if raw else _flatten(out)), W, H


# --------------------------------------------------------------------------
# 胶囊小标签（HUD / 状态栏）
# --------------------------------------------------------------------------
def render_pill(text, fg=WHITE, bg=(13, 22, 40, 240), border=(34, 211, 238, 190),
                size=14, pad_x=14, pad_y=7, radius=None, bold=False, ss=3, border_w=1.5, raw=False):
    S = ss
    f = _font(size * S, bold)
    meas = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    tw = meas.textlength(text, font=f) / S
    W = int(tw + 2 * pad_x + 2)
    H = int(size * 1.35 + 2 * pad_y + 2)
    r = H // 2 if radius is None else radius
    img = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([1 * S, 1 * S, (W - 1) * S, (H - 1) * S], radius=r * S,
                        fill=bg, outline=border, width=max(1, int(border_w * S)))
    d.text((W * S / 2, H * S / 2 - S), text, font=f, fill=fg, anchor="mm")
    img = img.resize((W, H), Image.LANCZOS)
    return (img if raw else _flatten(img)), W, H


# --------------------------------------------------------------------------
# 虚拟光标箭头（热点在左上尖角）
# --------------------------------------------------------------------------
def render_cursor(raw=False):
    S = 4
    W, H = 40, 52  # 逻辑尺寸
    pts = [(10, 10), (10, 38), (17, 31), (21, 42), (26, 40), (22, 29), (31, 29)]
    body = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    glow = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.polygon([(x * S, y * S) for x, y in pts], fill=(34, 211, 238, 230))
    glow = glow.filter(ImageFilter.GaussianBlur(2.2 * S))
    d = ImageDraw.Draw(body)
    d.polygon([(x * S, y * S) for x, y in pts], fill=(248, 250, 252, 255))
    d.line([(x * S, y * S) for x, y in pts] + [(pts[0][0] * S, pts[0][1] * S)],
           fill=(8, 145, 178, 255), width=int(1.5 * S), joint="curve")
    out = Image.alpha_composite(glow, body)
    out = out.resize((W, H), Image.LANCZOS)
    return (out if raw else _flatten(out)), 10, 10  # 图, 热点 x, 热点 y


# --------------------------------------------------------------------------
# 目标点脉冲波纹（多帧循环）
# --------------------------------------------------------------------------
def render_pulse_frames(n=12, rmax=62, rmin=10, ss=3, raw=False):
    S = ss
    box = 2 * rmax + 12
    c = box / 2.0
    frames = []
    for i in range(n):
        t = i / (n - 1)
        r = rmin + (rmax - rmin) * t
        a = int(235 * ((1 - t) ** 1.7))
        w = max(1.0, 3.2 * (1 - 0.45 * t))
        img = Image.new("RGBA", (box * S, box * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse([(c - r) * S, (c - r) * S, (c + r) * S, (c + r) * S],
                  outline=(34, 211, 238, a), width=max(1, int(w * S)))
        glow = img.filter(ImageFilter.GaussianBlur(1.6 * S))
        out = Image.alpha_composite(glow, img)
        out = out.resize((box, box), Image.LANCZOS)
        frames.append(out if raw else _flatten(out))
    return frames
