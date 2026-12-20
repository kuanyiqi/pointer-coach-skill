# 小鼠标 PointerCoach · Agent Skill

> **一个「站在你旁边指路的 AI 教练」**：发光虚拟光标指到要点的位置，标注卡写清 **做什么 / 为什么 / 英文术语 / 快捷键**，中文语音同步播报；练完一遍自动「放手」。

本仓库把 [PointerCoach](.) 封装成标准 **Agent Skill**（`SKILL.md` + `scripts/` + `references/`），任何支持 Skills 的 AI Agent 装上后，就能**把教学视频/笔记变成带练剧本，并在 Windows 桌面上手把手带用户操作软件**。

## 仓库结构

```
pointer-coach-skill/
├─ README.md
└─ pointer-coach/              ← 把整个文件夹放进你的 skills 目录即可
   ├─ SKILL.md                 ← 技能说明（YAML frontmatter + 工作流）
   ├─ scripts/
   │  ├─ pointer_coach.py      ← 主程序（主菜单 / 覆盖层 / 录制 / 热键）
   │  ├─ render.py             ← 标注卡 / 光标 / 脉冲渲染（PIL）
   │  ├─ demo_ug_sketch.json   ← 演示剧本：UG 草图 8 步
   │  ├─ demo_wechat_save.json ← 演示剧本：微信保存文件 5 步
   │  ├─ 启动小鼠标.bat        ← 双击启动主菜单（无黑窗）
   │  └─ 启动小鼠标_调试.bat    ← 有黑窗，出错看报错
   └─ references/
      ├─ script-format.md          ← 剧本 JSON 全字段说明
      └─ video-to-script-prompt.md ← 字幕/笔记 → 剧本的提示词模板
```

## 安装

1. 下载本仓库（`Code → Download ZIP` 或 `git clone`）。
2. 把 **`pointer-coach`** 整个文件夹复制到你的 Agent skills 目录（如 `<workspace>/.user_skills/`）。
3. 安装运行依赖（Windows + Python 3.10+）：

```powershell
python -m pip install PySide6-Essentials pillow -i https://pypi.tuna.tsinghua.edu.cn/simple
```

## 快速使用

- **直接带练**：`python pointer_coach.py run scripts\demo_ug_sketch.json`
- **主菜单**：双击 `启动小鼠标.bat` → 选剧本 → ▶ 开始带练
- **✍ 输入需求让 AI 写剧本（v0.2）**：主菜单点「✍ 输入需求 · 让 AI 写剧本」→ 填软件+需求 → 复制提示词给豆包/DeepSeek → 粘回它返回的 JSON → 自动保存并开始带练（不需要 API key）
- **录新剧本**：`python pointer_coach.py record "剧本名" "软件名"`，鼠标指到要点按 **F6** 记一步，**F12** 保存
- **让 AI 生成剧本**：把视频字幕/笔记交给 Agent，按 `references/video-to-script-prompt.md` 输出 JSON，放进 `scripts/` 即可

| 场景 | 热键 |
|---|---|
| 带练中 | **F8** 下一步 · **F7** 上一步 · **F9** 重听/提示 · **F10** 隐藏 · **F11** 语音开关 · **F12** 退出 |
| 录制中 | **F6** 采集一步 · **F7** 撤销 · **F10** 隐藏 · **F12** 保存完成 |

**教练模式**：第 1 遍「手把手」→ 第 2 遍「只提醒」→ 第 3 遍起「考核」（删掉 `scripts/progress.json` 重置）。

## 说明

- 仅支持 **Windows 主屏**；程序只画**点击穿透**的透明覆盖层，不替用户点击、不修改任何软件。
- 本仓库**不含** PySide6 运行库（`libs/`，200MB+），首次使用按上面 `pip install` 安装即可。
- 详细字段、坐标换算、`check` 校验点见 `pointer-coach/references/script-format.md`。
