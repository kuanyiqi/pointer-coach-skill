---
name: pointer-coach
description: "小鼠标 PointerCoach：把教学视频字幕、口播稿、步骤笔记或口述整理成可运行的「带练剧本」JSON，并在 Windows 桌面上启动全屏透明覆盖层——发光虚拟光标指到要点的位置，旁边标注卡写明操作、为什么、英文术语与快捷键，同时中文语音播报；自带教练模式（第 1 遍手把手 → 第 2 遍只提醒 → 第 3 遍考核）与 F6 录制新剧本。当用户说：教我用某个软件/把这段视频或笔记做成一步步指引/用虚拟鼠标或光标带我操作/生成 PointerCoach 剧本/小鼠标带练/开始录制操作步骤/把操作拆成步骤并在屏幕上指路（UG、CAD、ANSYS、剪映、微信、Office 等任何软件）时使用。"
---

# 小鼠标 PointerCoach（屏幕带练教练）

把操作知识变成剧本 JSON，再由透明覆盖层的虚拟光标 + 标注卡 + 语音带着用户在自己电脑上实操。本 skill 自带完整可运行程序与格式参考。

## 路径约定

- `SKILL_DIR`：本 SKILL.md 所在目录
- 主程序：`<SKILL_DIR>/scripts/pointer_coach.py`（渲染模块 `render.py` 同目录）
- 剧本目录：`<SKILL_DIR>/scripts/`（每个 `*.json` 就是一个剧本，文件名即剧本名）
- 进度文件：`<SKILL_DIR>/scripts/progress.json`（每练完一遍计数，删掉即重置教练模式）

## 环境前提（仅 Windows 桌面）

1. 先检查依赖：`python -c "import PySide6, PIL"`；缺了就装：
   `python -m pip install PySide6-Essentials pillow -i https://pypi.tuna.tsinghua.edu.cn/simple`
2. 可选（v0.3 视觉自动定位用）：`python -c "import winocr, numpy"`，缺了就装：
   `python -m pip install winocr numpy -i https://pypi.tuna.tsinghua.edu.cn/simple`
   （不装也能用，只是录制 F5 自动定位与剧本 `locate` 字段自动指路不可用；v0.3.1 起模板匹配为纯 numpy 实现，不再需要 opencv）
3. 程序是**真实桌面 GUI**（全屏透明置顶覆盖层 + Win32 全局热键），必须在有交互桌面的 Windows 上运行；若当前环境没有桌面（云主机等），就产出剧本 JSON 并给出本地启动命令，让用户在自己电脑上跑。
4. 程序内已设 `QT_ENABLE_HIGHDPI_SCALING=0` 等，不要改动；若 `<SKILL_DIR>/scripts/libs/` 存在会优先加载（可选，不随仓库分发）。

## 工作流程（按用户意图选一个或串联）

### 1) 生成 / 改写剧本（视频或笔记 → 剧本 JSON）

> 程序主菜单还内置了 **「✍ 输入需求 · 让 AI 写剧本」**（v0.2）：填「软件/主题 + 我想做什么 + 可选字幕」→ ① 复制提示词给豆包/DeepSeek 等聊天的 AI → ② 把返回的 JSON 粘回 → 自动保存到 `scripts/` 并立刻开始带练（不依赖 API key）。

1. 读 `references/script-format.md` 掌握全部字段与约束。
2. 用 `references/video-to-script-prompt.md` 里的提示词模板，把用户给的字幕 / 口播稿 / 笔记 / 口述整理成 JSON：
   - 只保留"屏幕上看得见的动作"，闲聊广告全删；一步只做一件事、按真实顺序；
   - `title` ≤12 字动词开头，`action` ≤30 字，`why` ≤25 字，写 `en`、`command`（没有就留空）；
   - 不确定的动作在 `action` 末尾加"（待核对）"，不编造菜单名。
3. 坐标：`rx/ry` 是 0~1 的相对屏幕比例（`rx=x/屏宽, ry=y/屏高`）。AI 无法凭空知道按钮在哪 → 两个办法：
   - 写 `locate`（v0.3 推荐）：步骤只给 `{"locate": {"menu_path": "Main Menu > Preprocessor > ... > 末级项"}}`，带练时程序截屏自动找菜单高亮条/OCR 定位，不用编坐标；按钮是图标时写 `{"locate": {"template": "按钮小图.png"}}`
   - 或先给合理估计并在 `description` 写明"坐标为估计，建议录制校正"，引导用户用录制模式校正；
4. `check` 颜色校验点只在用户明确要求时写；
5. 写入 `<SKILL_DIR>/scripts/<短名>.json`（UTF-8、`ensure_ascii=False`、`indent=2`），再用 Python `json.load` 验证可解析且 `steps` 非空。

### 2) 开始带练（运行）

- 直接启动：`python "<SKILL_DIR>/scripts/pointer_coach.py" run "<SKILL_DIR>/scripts/<剧本>.json"`
- 用户自己双击：`<SKILL_DIR>/scripts/启动小鼠标.bat`（弹主菜单选剧本）；黑窗看报错用 `启动小鼠标_调试.bat`
- 带练热键：**F8** 下一步 · **F7** 上一步 · **F9** 重听/看提示 · **F10** 隐藏 · **F11** 语音开关 · **F12** 退出
- 告知用户教练模式：第 1 遍手把手 → 第 2 遍只提醒 → 第 3 遍起考核
- 后台启动（如 `Start-Process pythonw ...`）后要截图确认覆盖层和光标已出现，再让用户开始操作。

### 3) 录制新剧本（采集精确坐标）

1. 让用户先打开目标软件并摆好界面，再运行：`python "<SKILL_DIR>/scripts/pointer_coach.py" record "剧本名" "软件名"`
2. 用户把鼠标移到要点处按 **F6** → 在弹窗填标题/操作/为什么/英文/命令 → 回车记一步；嫌手移不准时按 **F5** 自动定位（截屏 OCR + 菜单高亮条检测，弹出文字列表点选一条即自动填坐标）；**F7** 撤销上一步；**F12** 保存并完成（写入 `<SKILL_DIR>/scripts/<剧本名>.json`）
3. 快捷键是全局的且弹窗会抢焦点——必须由用户本人按键，AI 不要模拟按键代填；录完可让 AI 润色 JSON 文案（不动坐标）。

### 4) 排查问题

| 现象 | 处理 |
|---|---|
| `ModuleNotFoundError: PySide6 / PIL` | 按"环境前提"装依赖 |
| 双击没反应 | 改用 `启动小鼠标_调试.bat` 看报错 |
| 光标位置不对 | 换分辨率/窗口移动后坐标失效 → 重录，或把 `x,y` 改成 `rx,ry` |
| 想重新从"手把手"开始 | 删除 `scripts/progress.json` |
| 多显示器 | 仅支持主屏 |

## 边界

- 程序只画点击穿透的覆盖层"指路"，不替用户点鼠标、不改用户软件；按 F8 才进入下一步（写了 `check` 的步骤会先校验目标点颜色）。
- 不要把 `libs/`（PySide6 运行库）或 `progress.json` 提交到 GitHub。

## 参考文件

- `references/script-format.md` — 剧本 JSON 全字段说明、坐标换算、check、progress 与热键
- `references/video-to-script-prompt.md` — 字幕/笔记 → 剧本的提示词模板（含校验点提示词）