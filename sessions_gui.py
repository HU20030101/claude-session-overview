# -*- coding: utf-8 -*-
"""对话总览 —— 把所有 Claude 对话列在一个窗口里，点一下就接着聊

双击桌面「对话总览」打开。用 pythonw 启动，所以不会出现黑窗口。
接着聊时开的是 PowerShell（不是 cmd），中文不会乱码。
"""
import base64
import json
import os
import subprocess
import tkinter as tk
from tkinter import messagebox, simpledialog

HOME = os.path.expanduser("~")
PROJECTS = os.path.join(HOME, ".claude", "projects")
TOOLS = os.path.join(HOME, ".claude", "tools")
NAMES_FILE = os.path.join(TOOLS, "session-names.json")
TRASH_DIR = os.path.join(TOOLS, "trash")

# ── 配色（和 WorkBuddy 控制台保持一致）────────────────────
BG = "#eef2f7"
CARD = "#ffffff"
HEAD = "#1b3a5c"
ACCENT = "#2f7cf6"
GREEN = "#18a06d"
GRAY = "#7a8797"
TXT = "#1f2937"
LINE = "#dbe3ec"
FONT = "Microsoft YaHei UI"

CREATE_NEW_CONSOLE = 0x00000010
DETACHED = 0x00000008
NO_WINDOW = 0x08000000

# Claude Code 启动子进程时，会往环境变量里塞一堆"我是子会话"的标记
# （CLAUDE_CODE_CHILD_SESSION / CLAUDE_CODE_SESSION_ID / CLAUDECODE …）。
# 这些标记会一路继承下去：从 Claude Code 里启动本工具 → 本工具再开窗口 → 新窗口里的
# Claude Code 以为自己是子会话，于是关掉对话记录，弹黄色警告
# "Transcript saving is off — inherited CLAUDE_CODE_CHILD_SESSION marker"。
# 所以开窗口之前必须把这些变量清掉。
KEEP_ENV = {"CLAUDE_CONFIG_DIR"}          # 这个是真配置，别误删
CLEAR_ENV_PS = (
    "Get-ChildItem Env: | "
    "Where-Object { $_.Name -like 'CLAUDE*' -and $_.Name -ne 'CLAUDE_CONFIG_DIR' } | "
    "Remove-Item -ErrorAction SilentlyContinue; "
)


def clean_env():
    """去掉 Claude Code 会话标记后的环境变量副本"""
    return {k: v for k, v in os.environ.items()
            if not (k.startswith("CLAUDE") and k not in KEEP_ENV)}


# ── 读对话记录 ────────────────────────────────────────
def load_names():
    try:
        with open(NAMES_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_names(obj):
    os.makedirs(os.path.dirname(NAMES_FILE), exist_ok=True)
    with open(NAMES_FILE, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)


def read_session(path):
    """扫一个对话文件。返回 None 表示这条不值得列出来。"""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            raw = fh.read()
    except Exception:
        return None

    title = cwd = ts = first_prompt = None
    msgs = 0
    for line in raw.split("\n"):
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        t = o.get("aiTitle")
        if not title and isinstance(t, str) and t.strip():
            title = t.strip()
        # 只认"最开始"的工作目录：它才是这个对话真正的家。
        # 聊到后面目录可能会漂（中途 cd 过），漂了的地方还原不出对话。
        if not cwd and o.get("cwd"):
            cwd = o["cwd"]
        if o.get("timestamp"):
            ts = o["timestamp"]
        if o.get("type") in ("user", "assistant"):
            msgs += 1
        if not first_prompt and o.get("type") == "user":
            c = (o.get("message") or {}).get("content")
            if isinstance(c, str):
                txt = c
            elif isinstance(c, list):
                txt = ""
                for x in c:
                    if isinstance(x, dict) and x.get("type") == "text":
                        txt = x.get("text") or ""
                        break
            else:
                txt = ""
            txt = txt.strip()
            if txt and not txt.startswith("<") and not txt.startswith("Caveat:"):
                first_prompt = txt

    if msgs < 2:
        return None
    return {
        "id": os.path.basename(path)[:-6],
        "title": " ".join((title or first_prompt or "(无标题)").split())[:120],
        "cwd": cwd or HOME,
        "ts": ts or "",
        "msgs": msgs,
        "file": path,
    }


def scan():
    out = []
    try:
        dirs = [d for d in os.listdir(PROJECTS)
                if os.path.isdir(os.path.join(PROJECTS, d))]
    except Exception:
        return out
    for d in dirs:
        full = os.path.join(PROJECTS, d)
        try:
            files = [f for f in os.listdir(full) if f.endswith(".jsonl")]
        except Exception:
            continue
        for f in files:
            s = read_session(os.path.join(full, f))
            if s:
                out.append(s)
    out = _merge_duplicates(out)
    out.sort(key=lambda x: x["ts"], reverse=True)
    return out


def _merge_duplicates(sessions):
    """同一个会话 ID 出现在多个项目目录时合成一条。

    桌面版（Claude Code Haha 等）按"当前打开的文件夹"决定存哪，切了文件夹
    就会把同一个对话另存一份到新目录，于是总览里出现两个同名条目。
    合并后保留消息最多的一份做代表（它的 cwd 才是对话真正的家），
    其余文件记在 duplicates 里，删除时一起清掉。
    """
    by_id = {}
    for s in sessions:
        by_id.setdefault(s["id"], []).append(s)

    merged = []
    for sid, group in by_id.items():
        if len(group) == 1:
            s = group[0]
            s["files"] = [s["file"]]
            s["duplicates"] = []
            merged.append(s)
            continue

        group.sort(key=lambda x: (x["msgs"], x["ts"]), reverse=True)
        keep = dict(group[0])
        others = group[1:]
        keep["msgs"] = max(x["msgs"] for x in group)
        keep["ts"] = max(x["ts"] for x in group)
        keep["files"] = [x["file"] for x in group]
        keep["duplicates"] = [x["file"] for x in others]
        merged.append(keep)
    return merged


def pretty_dir(p):
    """C:\\Users\\me\\Desktop\\demo  →  桌面 / demo"""
    p = p.rstrip("\\/")
    home = HOME.rstrip("\\/")
    if p.lower() == home.lower():
        return "主目录"
    if p.lower().startswith(home.lower() + os.sep):
        p = p[len(home) + 1:]
    alias = {"Desktop": "桌面", "Documents": "文档",
             "Downloads": "下载", "Videos": "视频"}
    parts = [alias.get(x, x) for x in p.replace("/", os.sep).split(os.sep) if x]
    return " / ".join(parts)


def dot_color(text):
    h = 0
    for ch in text:
        h = (h * 31 + ord(ch)) % 360
    return hsl_hex(h / 360.0, 0.62, 0.58)


def folder_colors(dirs):
    """给每个文件夹分配一个互相区分明显的颜色。

    用"黄金角"逐个错开色相，比散列更不容易撞色；
    按文件夹名字排序，所以只要文件夹不增减，颜色就一直稳定。
    """
    out = {}
    for i, d in enumerate(sorted(set(dirs))):
        out[d] = hsl_hex((i * 137.508 % 360) / 360.0, 0.60, 0.50)
    return out


def hsl_hex(h, s, l):
    def f(n):
        k = (n + h * 12) % 12
        a = s * min(l, 1 - l)
        return l - a * max(-1, min(k - 3, 9 - k, 1))
    r, g, b = int(f(0) * 255), int(f(8) * 255), int(f(4) * 255)
    return "#%02x%02x%02x" % (r, g, b)


def when_text(ts):
    """今天 10:46 / 10月9日 / 2025/9/3"""
    if not ts:
        return "--"
    try:
        import datetime
        d = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
    except Exception:
        return "--"
    now = datetime.datetime.now(d.tzinfo)
    if d.date() == now.date():
        return d.strftime("%H:%M")
    if d.year == now.year:
        return "%d月%d日" % (d.month, d.day)
    return "%d/%d/%d" % (d.year, d.month, d.day)


def day_key(ts):
    try:
        import datetime
        d = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
    except Exception:
        return "更早"
    now = datetime.datetime.now(d.tzinfo)
    diff = (now.date() - d.date()).days
    if diff <= 0:
        return "今天"
    if diff == 1:
        return "昨天"
    if diff < 7:
        return "最近一周"
    if diff < 30:
        return "最近一个月"
    return "%d年%d月" % (d.year, d.month)


# ── 开新窗口（用 PowerShell，中文不乱码）──────────────────
def launch(cwd, claude_args):
    if not cwd or not os.path.isdir(cwd):
        cwd = HOME
    # 用 base64 传脚本：绕开所有引号/分号转义问题，Windows Terminal 也不会把分号当分隔符
    script = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
        "$OutputEncoding=[Text.Encoding]::UTF8; "
        "$env:PYTHONIOENCODING='utf-8'; "
        "chcp 65001 > $null; "
        + CLEAR_ENV_PS +
        "claude " + " ".join(claude_args)
    )
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    # 优先用 PowerShell 7（编码处理比自带的 5.1 好），没装就退回 5.1
    pwsh7 = r"C:\Program Files\PowerShell\7\pwsh.exe"
    exe = pwsh7 if os.path.exists(pwsh7) else "powershell.exe"
    ps = [exe, "-NoExit", "-EncodedCommand", enc]
    env = clean_env()   # 别把"子会话"标记带进去

    # 优先 Windows Terminal（字体和中文渲染更好），没装就退回普通 PowerShell 窗口
    try:
        subprocess.Popen(["wt.exe", "-d", cwd, "--"] + ps, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=DETACHED)
        return True
    except (FileNotFoundError, OSError):
        pass
    try:
        subprocess.Popen(ps, cwd=cwd, env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL,
                         creationflags=CREATE_NEW_CONSOLE)
        return True
    except Exception:
        return False


# ── 界面 ──────────────────────────────────────────────
class App:
    def __init__(self, root):
        self.root = root
        self.names = load_names()
        self.all = []
        self.keyword = ""
        self.cols = 2

        root.title("对话总览")
        root.configure(bg=BG)
        self._center(1060, 740)
        root.minsize(720, 480)

        self._build_header()
        self._build_search()
        self._build_list()

        self.reload()

    # ── 窗口 ──
    def _center(self, w, h):
        # 屏幕缩放（比如 125%）下按比例放大，否则窗口会显得小
        try:
            scale = self.root.winfo_fpixels("1i") / 96.0
        except Exception:
            scale = 1.0
        w, h = int(w * scale), int(h * scale)
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2),
                                            max(0, (sh - h) // 2 - 30)))

    def _build_header(self):
        head = tk.Frame(self.root, bg=HEAD, height=76)
        head.pack(fill="x")
        head.pack_propagate(False)

        left = tk.Frame(head, bg=HEAD)
        left.pack(side="left", padx=22, pady=12)
        tk.Label(left, text="对话总览", bg=HEAD, fg="white",
                 font=(FONT, 16, "bold")).pack(anchor="w")
        self.lbl_count = tk.Label(left, text="读取中…", bg=HEAD, fg="#a8c4e0",
                                  font=(FONT, 9))
        self.lbl_count.pack(anchor="w")

        right = tk.Frame(head, bg=HEAD)
        right.pack(side="right", padx=22)
        self._head_btn(right, "＋ 新建对话", self.act_new, ACCENT).pack(side="right")
        self._head_btn(right, "刷新", self.reload, "#3d5f85").pack(side="right", padx=(0, 8))

    def _head_btn(self, parent, text, fn, color):
        b = tk.Label(parent, text=text, bg=color, fg="white",
                     font=(FONT, 10, "bold"), padx=16, pady=8, cursor="hand2")
        b.bind("<Button-1>", lambda e: fn())
        b.bind("<Enter>", lambda e: b.configure(bg=_lighten(color)))
        b.bind("<Leave>", lambda e: b.configure(bg=color))
        return b

    def _build_search(self):
        wrap = tk.Frame(self.root, bg=BG)
        wrap.pack(fill="x", padx=18, pady=(12, 4))
        box = tk.Frame(wrap, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        box.pack(fill="x")
        tk.Label(box, text="搜索", bg=CARD, fg=GRAY, font=(FONT, 9)).pack(side="left", padx=(12, 6), pady=8)
        self.var_q = tk.StringVar()
        self.var_q.trace_add("write", lambda *_: self.render())
        ent = tk.Entry(box, textvariable=self.var_q, bd=0, bg=CARD, fg=TXT,
                       font=(FONT, 11), insertbackground=TXT)
        ent.pack(side="left", fill="x", expand=True, padx=(0, 12), pady=8)
        ent.bind("<Escape>", lambda e: self.var_q.set(""))

    def _build_list(self):
        outer = tk.Frame(self.root, bg=BG)
        outer.pack(fill="both", expand=True, padx=18, pady=(4, 16))

        self.canvas = tk.Canvas(outer, bg=BG, highlightthickness=0)
        sb = tk.Scrollbar(outer, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.inner = tk.Frame(self.canvas, bg=BG)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>",
                        lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _on_wheel(self, e):
        try:
            self.canvas.yview_scroll(int(-e.delta / 120), "units")
        except Exception:
            pass

    def _on_resize(self, e):
        self.canvas.itemconfigure(self.win, width=e.width)
        self.canvas_w = e.width
        # 每列至少 400px，不然卡片会被挤到超出窗口
        cols = max(1, int(e.width // 400))
        if cols != self.cols:
            self.cols = cols
            self.render()

    # ── 数据 ──
    def reload(self):
        self.names = load_names()
        self.all = scan()
        self.render()

    def visible(self):
        if not self.keyword:
            return self.all
        k = self.keyword.lower()
        out = []
        for s in self.all:
            name = self.names.get(s["id"]) or s["title"]
            blob = (name + " " + s["title"] + " " + pretty_dir(s["cwd"])).lower()
            if k in blob:
                out.append(s)
        return out

    # ── 画卡片 ──
    def render(self):
        self.keyword = self.var_q.get().strip()
        for w in self.inner.winfo_children():
            w.destroy()

        items = self.visible()
        total = len(self.all)
        folders = len({pretty_dir(s["cwd"]) for s in self.all})
        # 颜色按"全部对话"算，这样搜索过滤时卡片颜色不会跳
        self.colors = folder_colors([pretty_dir(s["cwd"]) for s in self.all])
        # 每列实际有多宽 —— 标题按这个宽度换行，长标题才不会把卡片撑爆
        width = getattr(self, "canvas_w", 1000)
        self.colw = max(220, (width - 10 * self.cols) // self.cols)
        if self.keyword:
            self.lbl_count.configure(text="找到 %d 个（共 %d 个对话）" % (len(items), total))
        else:
            self.lbl_count.configure(text="%d 个对话 · %d 个文件夹" % (total, folders))

        if not items:
            tk.Label(self.inner, text=("没找到含「%s」的对话" % self.keyword) if self.keyword
                     else "还没有对话记录", bg=BG, fg=GRAY,
                     font=(FONT, 12)).pack(pady=60)
            return

        groups = []
        for s in items:
            k = day_key(s["ts"])
            if not groups or groups[-1][0] != k:
                groups.append((k, []))
            groups[-1][1].append(s)

        for title, arr in groups:
            bar = tk.Frame(self.inner, bg=BG)
            bar.pack(fill="x", pady=(14, 6))
            tk.Label(bar, text=title, bg=BG, fg=GRAY,
                     font=(FONT, 9, "bold")).pack(side="left")
            tk.Frame(bar, bg=LINE, height=1).pack(side="left", fill="x",
                                                  expand=True, padx=(10, 0))
            grid = tk.Frame(self.inner, bg=BG)
            grid.pack(fill="x")
            for c in range(self.cols):
                grid.columnconfigure(c, weight=1, uniform="card")
            for i, s in enumerate(arr):
                self._card(grid, s, i // self.cols, i % self.cols)

    def _card(self, parent, s, row, col):
        folder = pretty_dir(s["cwd"])
        color = getattr(self, "colors", {}).get(folder, GRAY)
        c = tk.Frame(parent, bg=CARD, highlightbackground=LINE,
                     highlightthickness=1, cursor="hand2")
        c.grid(row=row, column=col, padx=5, pady=5, sticky="nsew")

        tk.Frame(c, bg=color, width=4).pack(side="left", fill="y")
        body = tk.Frame(c, bg=CARD)
        body.pack(side="left", fill="both", expand=True, padx=13, pady=11)

        name = self.names.get(s["id"]) or s["title"]
        t = tk.Label(body, text=name, bg=CARD, fg=TXT, font=(FONT, 11, "bold"),
                     anchor="w", justify="left",
                     wraplength=max(150, getattr(self, "colw", 320) - 78))
        t.pack(fill="x")

        meta = tk.Frame(body, bg=CARD)
        meta.pack(fill="x", pady=(9, 0))
        show = folder if len(folder) <= 18 else folder[:17] + "…"
        tk.Label(meta, text=" ● " + show, bg=CARD, fg=color,
                 font=(FONT, 8), anchor="w").pack(side="left")
        tk.Label(meta, text=when_text(s["ts"]) + " · %d 条" % s["msgs"],
                 bg=CARD, fg=GRAY, font=(FONT, 8)).pack(side="right")

        acts = tk.Frame(body, bg=CARD)
        acts.pack(fill="x", pady=(9, 0))
        self._mini(acts, "继续对话", lambda: self.act_open(s), ACCENT, bold=True)
        self._mini(acts, "改名", lambda: self.act_rename(s), GRAY)
        self._mini(acts, "删除", lambda: self.act_delete(s), "#d63b3b")

        # 整张卡片都能点（子控件也绑上）
        for w in (c, body, t, meta):
            w.bind("<Button-1>", lambda e, x=s: self.act_open(x))
        for w in (c, body):
            w.bind("<Enter>", lambda e, f=c: f.configure(highlightbackground=color))
            w.bind("<Leave>", lambda e, f=c: f.configure(highlightbackground=LINE))

    def _mini(self, parent, text, fn, color, bold=False):
        b = tk.Label(parent, text=text, bg=CARD, fg=color, cursor="hand2",
                     font=(FONT, 9, "bold") if bold else (FONT, 9))
        b.pack(side="left", padx=(0, 12))
        b.bind("<Button-1>", lambda e: fn())
        b.bind("<Enter>", lambda e: b.configure(fg=_lighten(color)))
        b.bind("<Leave>", lambda e: b.configure(fg=color))
        return b

    # ── 动作 ──
    def act_open(self, s):
        cwd = s["cwd"]
        if not os.path.isdir(cwd):
            cwd = HOME
        if launch(cwd, ["--resume", s["id"]]):
            self.status("已打开：%s" % (self.names.get(s["id"]) or s["title"]))
        else:
            messagebox.showerror("打开失败", "没能启动 PowerShell 窗口。")

    def act_new(self):
        if launch(HOME, []):
            self.status("已打开新对话")

    def act_rename(self, s):
        cur = self.names.get(s["id"], "")
        v = simpledialog.askstring(
            "改名", "给它起个名字（留空＝恢复自动标题）：",
            initialvalue=cur, parent=self.root)
        if v is None:
            return
        v = v.strip()
        if v:
            self.names[s["id"]] = v
        else:
            self.names.pop(s["id"], None)
        save_names(self.names)
        self.render()
        self.status("已改名" if v else "已恢复自动标题")

    def act_delete(self, s):
        name = self.names.get(s["id"]) or s["title"]
        if not messagebox.askyesno(
                "删除对话",
                "把「%s」移入回收站？\n\n文件会挪到 tools\\trash，随时能捞回来。" % name):
            return
        try:
            os.makedirs(TRASH_DIR, exist_ok=True)
            os.replace(s["file"], os.path.join(TRASH_DIR, os.path.basename(s["file"])))
            self.names.pop(s["id"], None)
            save_names(self.names)
            self.all = [x for x in self.all if x["id"] != s["id"]]
            self.render()
            self.status("已移入回收站")
        except Exception as e:
            messagebox.showerror("删除失败", str(e))

    def status(self, msg):
        self.lbl_count.configure(text=msg)


def _lighten(hexcolor):
    try:
        r = int(hexcolor[1:3], 16)
        g = int(hexcolor[3:5], 16)
        b = int(hexcolor[5:7], 16)
        f = lambda v: min(255, int(v + (255 - v) * 0.35))
        return "#%02x%02x%02x" % (f(r), f(g), f(b))
    except Exception:
        return hexcolor


def main():
    # 本工具可能是从 Claude Code 里启动的，先把"子会话"标记从自己的环境里摘掉，
    # 免得传给下面新开的窗口
    for k in [k for k in os.environ
              if k.startswith("CLAUDE") and k not in KEEP_ENV]:
        os.environ.pop(k, None)
    # 必须先声明"高分屏感知"，再建窗口，否则 125% 缩放的屏幕上是糊的
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
