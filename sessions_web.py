# -*- coding: utf-8 -*-
"""对话总览（锤子风网页版）

用 PyWebView 开一个原生窗口，界面是 Smartisan OS 风格。
扫描/打开/改名/删除等逻辑全部复用 sessions_gui.py。
"""
import json
import os
import sys

# 无控制台打包时 stdout/stderr 是 None，任何写入都会崩 —— 先兜底
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import webview

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)

import sessions_gui as core  # noqa: E402  复用原有逻辑

UI_DIR = os.path.join(TOOLS, "sessions_ui")
UI_FILE = os.path.join(UI_DIR, "index.html")
if not os.path.exists(UI_FILE):
    UI_FILE = os.path.join(getattr(sys, "_MEIPASS", TOOLS), "sessions_ui", "index.html")


class Api:
    def __init__(self):
        self.sessions = []

    def _reload(self):
        self.sessions = core.scan()
        return self.sessions

    def get_sessions(self):
        ss = self._reload()
        names = core.load_names()
        dirs = [core.pretty_dir(s["cwd"]) for s in ss]
        colors = core.folder_colors(dirs)
        out = []
        for s in ss:
            folder = core.pretty_dir(s["cwd"])
            # 桌面版换文件夹后会把同一对话另存一份，这里带上副本数，
            # 让用户知道这条记录横跨了几个文件夹（而不是以为出现了两个项目）
            merged = len(s.get("duplicates") or [])
            out.append({
                "id": s["id"],
                "title": names.get(s["id"]) or s["title"],
                "renamed": s["id"] in names,
                "folder": folder,
                "color": colors.get(folder, "#7a8797"),
                "when": core.when_text(s["ts"]),
                "day": core.day_key(s["ts"]),
                "msgs": s["msgs"],
                "merged": merged,
            })
        return {"sessions": out}

    def open_session(self, sid):
        s = next((x for x in self.sessions if x["id"] == sid), None)
        if not s:
            self._reload()
            s = next((x for x in self.sessions if x["id"] == sid), None)
        if not s:
            return {"ok": False, "error": "找不到这个对话"}
        cwd = s["cwd"] if os.path.isdir(s["cwd"]) else core.HOME
        return {"ok": core.launch(cwd, ["--resume", sid])}

    def new_session(self):
        return {"ok": core.launch(core.HOME, [])}

    def rename(self, sid, name):
        names = core.load_names()
        name = (name or "").strip()
        if name:
            names[sid] = name
        else:
            names.pop(sid, None)
        core.save_names(names)
        return {"ok": True}

    def delete(self, sid):
        s = next((x for x in self.sessions if x["id"] == sid), None)
        if not s:
            return {"ok": False, "error": "找不到这个对话"}
        files = s.get("files") or [s["file"]]
        try:
            os.makedirs(core.TRASH_DIR, exist_ok=True)
            for f in files:
                if not os.path.exists(f):
                    continue
                dst = os.path.join(core.TRASH_DIR, os.path.basename(f))
                if os.path.exists(dst):
                    dst = dst + ".%d" % int(__import__("time").time())
                os.replace(f, dst)
        except Exception as e:
            return {"ok": False, "error": str(e)}
        names = core.load_names()
        names.pop(sid, None)
        core.save_names(names)
        return {"ok": True}

    def open_trash(self):
        try:
            os.makedirs(core.TRASH_DIR, exist_ok=True)
            os.startfile(core.TRASH_DIR)
            return {"ok": True}
        except Exception:
            return {"ok": False}


def main():
    # 单实例保护
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, "SessionsOverview_SingleInstance")
        if kernel32.GetLastError() == 183:
            try:
                u32 = ctypes.windll.user32
                hwnd = u32.FindWindowW(None, "对话总览")
                if hwnd:
                    u32.ShowWindow(hwnd, 9)
                    u32.SetForegroundWindow(hwnd)
            except Exception:
                pass
            return
        globals()["_mutex"] = handle
    except Exception:
        pass

    api = Api()
    webview.create_window(
        "对话总览",
        UI_FILE,
        js_api=api,
        width=1080,
        height=800,
        min_size=(820, 560),
        background_color="#ececeb",
    )
    webview.start(debug=False)


if __name__ == "__main__":
    main()
