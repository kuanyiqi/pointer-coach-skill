# -*- coding: utf-8 -*-
"""
PointerCoach 视觉定位 · 81 步数据集基准评测（v2）
==================================================
拿 dataset/ 里 81 步的人工标注框（target.bbox）当标准答案，评测
vision_locate 的「按菜单路径找屏幕文字」效果。三种成功口径：
  S1 召回：任一查询候选被 OCR 找到
  S2 选单可用：任一候选的 top-8 命中里，有中心落在标注框（外扩 15px）内
               （对应录制模式 F5 弹 OCR 列表让用户挑一条的交互）
  S3 全自动：pick() 连续启发（分数优先 + 离上一步标注中心近）挑中的
               中心落在标注框内（对应带练模式写 locate 字段自动指路）
输出：ocr_benchmark.csv（逐步明细）+ 控制台汇总。
"""
import csv
import json
import os
import sys
import time

from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")

SKILL_SCRIPTS = r"C:\Users\qimea\AppData\Local\Doubao\User Data\Default\.doubao\agent_mode\workspace\.user_skills\pointer-coach\scripts"
sys.path.insert(0, SKILL_SCRIPTS)
import vision_locate as V

DATASET = r"C:\Users\qimea\Doubao\chats\2026-12-20\new-chat\dataset"
OUT_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocr_benchmark.csv")
EXPERIMENTS = ["wing_modal", "rivet", "coupling", "pin_contact", "cool_tube"]
PAD = 15


def inside(cx, cy, bb, pad=PAD):
    if cx is None or not bb:
        return False
    return max(0, bb[0] - pad) <= cx <= bb[2] + pad and max(0, bb[1] - pad) <= cy <= bb[3] + pad


def dist_to_label(cx, cy, bb):
    bxc, byc = (bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0
    return round(((cx - bxc) ** 2 + (cy - byc) ** 2) ** 0.5, 1)


def main():
    rows, summary = [], {}
    prev_center = None
    t0 = time.time()
    for exp in EXPERIMENTS:
        base = os.path.join(DATASET, exp)
        for name in sorted(os.listdir(base)):
            d = os.path.join(base, name)
            if not os.path.isdir(d) or not name.startswith("step_"):
                continue
            meta = json.load(open(os.path.join(d, "step.json"), encoding="utf-8"))
            bb = meta.get("target", {}).get("bbox")
            src = meta.get("target", {}).get("source", "?")
            img = Image.open(os.path.join(d, "screenshot.png"))
            cands = V.query_candidates(meta.get("menu_path", ""))
            t1 = time.time()
            all_hits = []
            for c in cands:
                all_hits += V.find_text(img, c)
            hl = V.find_highlight(img, region=(0, 60, 480, img.height))
            dt = time.time() - t1
            s1 = len(all_hits) > 0
            any_in = any(inside(h["center"][0], h["center"][1], bb) for h in all_hits)
            s4 = inside(hl["center"][0], hl["center"][1], bb) if hl else False
            best = V.pick(all_hits, prev=prev_center)
            s3 = inside(best["center"][0], best["center"][1], bb) if best else False
            # 组合策略：优先高亮条，失败退回文字连续启发
            combo = hl if hl else best
            s3c = inside(combo["center"][0], combo["center"][1], bb) if combo else False
            if bb:
                prev_center = ((bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0)
            rows.append({
                "id": meta["id"], "source": src, "cands": " | ".join(cands[:4]),
                "S1_found": 1 if s1 else 0, "S2_any_in": 1 if any_in else 0,
                "S4_hl_in": 1 if s4 else 0, "S3_pick_in": 1 if s3 else 0,
                "S3c_combo_in": 1 if s3c else 0,
                "hl_bbox": [round(v) for v in hl["bbox"]] if hl else [],
                "pick_text": best["line"][:36] if best else "",
                "pick_dist": dist_to_label(*best["center"], bb) if best else None,
                "ocr_s": round(dt, 2), "label_bbox": bb,
            })
            s = summary.setdefault(src, {"n": 0, "s1": 0, "s2": 0, "s4": 0, "s3c": 0, "ocr": []})
            s["n"] += 1
            s["s1"] += s1
            s["s2"] += any_in
            s["s4"] += s4
            s["s3c"] += s3c
            s["ocr"].append(dt)
    with open(OUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("===== 汇总（总耗时 %.0fs，共 %d 步）=====" % (time.time() - t0, len(rows)))
    for src, s in sorted(summary.items()):
        print("%-24s n=%-3d | S1 找到 %d (%.0f%%) | S2 选单可成 %d (%.0f%%) | S4 高亮条 %d (%.0f%%) | 组合 %d (%.0f%%) | %.2fs/张"
              % (src, s["n"], s["s1"], 100.0 * s["s1"] / s["n"], s["s2"],
                 100.0 * s["s2"] / s["n"], s["s4"], 100.0 * s["s4"] / s["n"],
                 s["s3c"], 100.0 * s["s3c"] / s["n"], sum(s["ocr"]) / len(s["ocr"])))
    mh = summary.get("auto:menu_highlight", {"n": 0, "s1": 0, "s2": 0, "s4": 0, "s3c": 0})
    print("\n★ 主口径（68 步菜单高亮）：S1=%.0f%%  S2=%.0f%%  S4高亮=%.0f%%  高亮+文字组合=%.0f%%"
          % (100.0 * mh["s1"] / mh["n"], 100.0 * mh["s2"] / mh["n"],
             100.0 * mh["s4"] / mh["n"], 100.0 * mh["s3c"] / mh["n"]))
    print("明细已存:", OUT_CSV)


if __name__ == "__main__":
    main()
