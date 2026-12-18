# 对话总览 · 把 Claude Code 的历史对话摆出来

Claude Code 的对话记录是一堆散落的 `.jsonl` 文件，找起来很麻烦。这个小工具把它们按文件夹归类成卡片列表，点一下就在对应目录里 `claude --resume` 接着聊。

三种形态随便挑：

- **桌面版**（`sessions_gui.py`）：Tkinter 原生窗口，零依赖
- **锤子风网页壳**（`sessions_web.py` + `sessions_ui/`）：PyWebView 套网页界面，长得好看
- **浏览器版**（`sessions-server.mjs` + `sessions-ui.html`）：Node 本地服务 + 浏览器页面，命令行也能用 `sessions.mjs`

数据全部只读本机的 `~/.claude/projects`，不外传；改的名字存在 `session-names.json`，删掉的对话只是挪进 `trash/` 文件夹，随时能捞回来。

## 功能

- 自动扫描 `~/.claude/projects/*/*.jsonl`，提取标题、首句提问、消息数、时间
- 同一个对话在多个文件夹有副本时自动合并显示
- 搜索、改名字（不改原文件，另存对照表）、移到回收夹
- 点卡片打开新窗口接着聊：优先 Windows Terminal，其次 PowerShell 7 / 5；开窗之前会清掉 `CLAUDECODE*` 环境变量，避免新会话被误认成「子会话」而不存记录
- 名单 / 日期分组、按文件夹着色

## 运行

需要 Claude Code 用默认配置（`~/.claude/projects`）存过对话。

**桌面版**（Python 3.8+，标准库即可）：

```bash
python sessions_gui.py
```

**锤子风网页壳**（需要 `pip install pywebview`）：

```bash
python sessions_web.py
```

**浏览器版**（Node.js 18+）：

```bash
node sessions-server.mjs            # 启动并自动打开浏览器
node sessions-server.mjs --no-open  # 只启动服务
node sessions.mjs                   # 纯命令行版
```

浏览器版默认端口 8787，桌面版单实例运行。

## 文件说明

| 文件 | 作用 |
|------|------|
| `sessions_gui.py` | 桌面版主程序，同时是网页壳的「逻辑核心」 |
| `sessions_web.py` | PyWebView 壳，界面用 `sessions_ui/index.html` |
| `sessions_ui/index.html` | 锤子风界面 |
| `sessions-server.mjs` | 浏览器版本地服务（端口 8787） |
| `sessions-ui.html` | 浏览器版界面 |
| `sessions.mjs` | 命令行版 |
| `sessions.ico` | 图标 |

## 许可

MIT License
