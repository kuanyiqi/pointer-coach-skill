# 小鼠标 PointerCoach · Agent Skill（v0.3）

一个「站在你旁边指路的 AI 教练」：发光虚拟光标指到要点的位置，标注卡写清 **做什么 / 为什么 / 英文术语 / 快捷键**，中文语音同步播报；教练模式（第 1 遍手把手 → 第 2 遍只提醒 → 第 3 遍考核）练完一遍自动「放手」。

## v0.3 新功能：视觉自动定位（省时间核心）

- 录制时按 **F5 自动定位**：截屏 OCR 列出屏幕文字（菜单蓝色高亮条自动置顶、其余按离鼠标远近排序），点选一条即自动填坐标。
- 剧本步骤写 `locate` 字段就**不用写坐标**：带练时程序截屏自动找目标（菜单高亮条检测 → OCR 找文字 → 对话框/图标模板），换分辨率、换电脑都能用。
- 在 **81 步 ANSYS 实操数据集**上实测：菜单高亮条命中 **94%**、文字召回 **96%**，详见 `tools/benchmark/评测报告.docx`。
- 免安装版：`releases/PointerCoach-v0.3-win64.zip` 解压后双击 `PointerCoach.exe` 即用（含视觉模块，约 190MB 解压后）。

## 仓库结构

```
pointer-coach-skill/
├─ README.md
├─ pointer-coach/                  ← 把整个文件夹放进你的 skills 目录即可
│  ├─ SKILL.md                     ← 技能说明（frontmatter + 工作流）
│  ├─ scripts/
│  │  ├─ pointer_coach.py          ← 主程序（GUI 覆盖层 + 热键 + 录制 + AI 写剧本）
│  │  ├─ vision_locate.py          ← v0.3 视觉定位（OCR / 高亮条 / 对话框 / 模板）
│  │  ├─ render.py                 ← 标注卡/光标/波纹渲染
│  │  └─ *.json                    ← 示例剧本（UG 草图 / 微信保存 / ANSYS 网格 / 机翼模态自动定位）
│  └─ references/                  ← 剧本 JSON 格式 + 视频转剧本提示词
├─ tools/
│  ├─ run_tests.py                 ← 发版回归测试（81 步渲染 + 剧本校验 + 视觉冒烟）
│  └─ benchmark/                   ← 81 步基准评测脚本、明细 CSV、评测报告
├─ docs/产品升级计划.md             ← 12 周产品路线图
└─ releases/                       ← 免安装 exe 包（如已上传）
```

## 安装

1. 下载本仓库（Code → Download ZIP 或 `git clone`）。
2. 把 `pointer-coach` 整个文件夹复制到你的 Agent skills 目录（如 `<workspace>/.user_skills/`）。
3. 安装依赖（Windows + Python 3.10+）：

```bash
python -m pip install PySide6-Essentials pillow -i https://pypi.tuna.tsinghua.edu.cn/simple
python -m pip install winocr opencv-python -i https://pypi.tuna.tsinghua.edu.cn/simple   # 可选：视觉自动定位
```

## 快速使用

- **直接带练**：`python pointer_coach.py run scripts\demo_ug_sketch.json`
- **主菜单**：双击 `启动小鼠标.bat` → 选剧本 → ▶ 开始带练
- **✍ 输入需求让 AI 写剧本（v0.2）**：主菜单点「✍ 输入需求 · 让 AI 写剧本」→ 填软件+需求 → 复制提示词给豆包/DeepSeek → 粘回返回的 JSON → 自动保存并开始带练（不需要 API key）
- **录新剧本**：`python pointer_coach.py record "剧本名" "软件名"`，鼠标指到要点按 **F6** 记一步；嫌手移不准按 **F5** 自动定位（OCR 列表点选）；**F12** 保存
- **写自动定位剧本**：步骤只写 `{"locate": {"menu_path": "Main Menu > Preprocessor > ..."}}`，坐标交给程序（详见 `references/script-format.md`）

| 场景 | 热键 |
|---|---|
| 带练中 | F8 下一步 · F7 上一步 · F9 重听/提示 · F10 隐藏 · F11 语音开关 · F12 退出 |
| 录制中 | F6 在鼠标处采集 · **F5 自动定位** · F7 撤销 · F10 隐藏 · F12 保存完成 |

## 说明

- 仅支持 Windows 主屏；程序只画**点击穿透**的透明覆盖层指路，不替用户点击、不修改任何软件；视觉定位全程本地运行（Windows 自带 OCR + OpenCV），不联网、无 API key。
- 本仓库不含 PySide6 运行库（libs/），按上面 pip 安装即可；免安装版见 releases/。
- 详细字段、坐标换算、locate、check 校验见 `pointer-coach/references/script-format.md`。
