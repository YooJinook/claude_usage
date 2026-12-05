#!/usr/bin/env python3
"""Claude 사용량 데스크톱 위젯 (Windows / Linux 공용, tkinter).

- 드래그: 위젯을 마우스로 끌어서 이동 (위치 자동 저장)
- 우클릭: 새로고침 / 구독 한도 표시 / 항상 위 / 종료
"""
import json
import os
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_usage  # noqa: E402

REFRESH_MS = 60_000

if sys.platform == "win32":
    CONF_DIR = Path(os.environ.get("APPDATA", Path.home())) / "claude-usage-widget"
else:
    CONF_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "claude-usage-widget"
CONF_FILE = CONF_DIR / "config.json"
DEFAULT_CONF = {"x": 40, "y": 40, "use_api": True, "topmost": True, "alpha": 0.92}

BG, FG, DIM, TRACK = "#1e1e24", "#e8e6e3", "#8b8a92", "#33323a"
ACCENT = "#d97757"  # Claude 오렌지
FONT = "Segoe UI" if sys.platform == "win32" else "Noto Sans CJK KR"

LIMIT_NAMES = {
    "five_hour": "5시간 한도",
    "seven_day": "주간 한도",
    "seven_day_opus": "주간 (Opus)",
    "seven_day_sonnet": "주간 (Sonnet)",
}


def load_conf():
    try:
        return {**DEFAULT_CONF, **json.loads(CONF_FILE.read_text(encoding="utf-8"))}
    except Exception:
        return dict(DEFAULT_CONF)


def save_conf(conf):
    try:
        CONF_DIR.mkdir(parents=True, exist_ok=True)
        CONF_FILE.write_text(json.dumps(conf), encoding="utf-8")
    except OSError:
        pass


def fmt_tokens(n):
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def fmt_reset(iso):
    if not iso:
        return ""
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return ""
    secs = int((t - datetime.now(t.tzinfo)).total_seconds())
    if secs <= 0:
        return "곧 초기화"
    d, rem = divmod(secs, 86400)
    h, m = divmod(rem // 60, 60)
    left = f"{d}일 {h}시간" if d else (f"{h}시간 {m}분" if h else f"{m}분")
    return f"{left} 후 초기화 ({t.astimezone():%m/%d %H:%M})"


def fmt_age(ts):
    if not ts:
        return ""
    secs = int(time.time() - ts)
    if secs < 60:
        return "방금"
    m = secs // 60
    return f"{m}분 전" if m < 60 else f"{m // 60}시간 {m % 60}분 전"


def bar_color(pct):
    if pct >= 90:
        return "#e5534b"
    if pct >= 70:
        return "#e0a33a"
    return ACCENT


class Widget:
    def __init__(self):
        self.conf = load_conf()
        self.root = tk.Tk()
        self.root.title("Claude Usage")
        self.root.overrideredirect(True)  # 테두리 없는 창
        self.root.configure(bg=BG)
        self.root.geometry(f"+{self.conf['x']}+{self.conf['y']}")
        self.apply_window_flags()

        self.frame = tk.Frame(self.root, bg=BG, padx=14, pady=10)
        self.frame.pack(fill="both", expand=True)

        # 드래그 이동
        for w in (self.root, self.frame):
            w.bind("<ButtonPress-1>", self.drag_start)
            w.bind("<B1-Motion>", self.drag_move)
            w.bind("<ButtonRelease-1>", self.drag_end)
            w.bind("<Button-3>", self.show_menu)
            w.bind("<Button-2>", self.show_menu)  # macOS 등

        self.menu = tk.Menu(self.root, tearoff=0)
        self.api_var = tk.BooleanVar(value=self.conf["use_api"])
        self.top_var = tk.BooleanVar(value=self.conf["topmost"])
        self.menu.add_command(label="지금 새로고침", command=lambda: self.refresh(force=True))
        self.menu.add_checkbutton(label="구독 한도(%) 표시", variable=self.api_var, command=self.toggle_api)
        self.menu.add_checkbutton(label="항상 위", variable=self.top_var, command=self.toggle_top)
        self.menu.add_separator()
        self.menu.add_command(label="종료", command=self.root.destroy)

        self.data = None
        self.render()
        self.refresh()

    # ---- 창 동작 ----
    def apply_window_flags(self):
        self.root.attributes("-topmost", self.conf["topmost"])
        try:
            self.root.attributes("-alpha", self.conf["alpha"])
        except tk.TclError:
            pass

    def drag_start(self, e):
        self._dx, self._dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

    def drag_move(self, e):
        self.root.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def drag_end(self, _):
        self.conf["x"], self.conf["y"] = self.root.winfo_x(), self.root.winfo_y()
        save_conf(self.conf)

    def show_menu(self, e):
        self.menu.tk_popup(e.x_root, e.y_root)

    def toggle_api(self):
        self.conf["use_api"] = self.api_var.get()
        save_conf(self.conf)
        self.refresh()

    def toggle_top(self):
        self.conf["topmost"] = self.top_var.get()
        save_conf(self.conf)
        self.apply_window_flags()

    # ---- 데이터 ----
    def refresh(self, force=False):
        if getattr(self, "_job", None):
            self.root.after_cancel(self._job)
        use_api = self.conf["use_api"]

        def work():
            try:
                d = {"local": claude_usage.local_usage()}
                if use_api:
                    d["api"] = claude_usage.api_usage(
                        force=force, last_activity=d["local"]["last_activity"])
            except Exception as ex:  # 위젯이 죽지 않도록
                d = {"error": str(ex)}
            d["updated"] = datetime.now()
            self.root.after(0, self.on_data, d)

        threading.Thread(target=work, daemon=True).start()
        self._job = self.root.after(REFRESH_MS, self.refresh)

    def on_data(self, d):
        self.data = d
        self.render()

    # ---- 그리기 ----
    def label(self, text, size=9, color=FG, bold=False, pady=0):
        lb = tk.Label(self.frame, text=text, bg=BG, fg=color, anchor="w", justify="left",
                      font=(FONT, size, "bold" if bold else "normal"))
        lb.pack(fill="x", pady=pady)
        lb.bind("<ButtonPress-1>", self.drag_start)
        lb.bind("<B1-Motion>", self.drag_move)
        lb.bind("<ButtonRelease-1>", self.drag_end)
        lb.bind("<Button-3>", self.show_menu)
        return lb

    def bar(self, pct, width=220, height=8):
        c = tk.Canvas(self.frame, width=width, height=height, bg=BG, highlightthickness=0)
        c.create_rectangle(0, 0, width, height, fill=TRACK, outline="")
        c.create_rectangle(0, 0, max(2, width * min(pct, 100) / 100), height,
                           fill=bar_color(pct), outline="")
        c.pack(anchor="w", pady=(2, 2))
        c.bind("<ButtonPress-1>", self.drag_start)
        c.bind("<B1-Motion>", self.drag_move)
        c.bind("<ButtonRelease-1>", self.drag_end)
        c.bind("<Button-3>", self.show_menu)

    def render(self):
        for w in self.frame.winfo_children():
            w.destroy()
        self.label("✳ Claude 사용량", 11, ACCENT, bold=True, pady=(0, 6))

        d = self.data
        if d is None:
            self.label("불러오는 중…", color=DIM)
            return
        if "error" in d:
            self.label(f"오류: {d['error']}", color="#e5534b")
            return

        api = d.get("api")
        if api:
            if "error" in api:
                self.label(api["error"], 8, "#e0a33a", pady=(0, 4))
            else:
                if api.get("warning"):
                    self.label(api["warning"], 8, "#e0a33a", pady=(0, 4))
                age = fmt_age(api.get("fetched"))
                for key, v in api.get("limits", {}).items():
                    pct = v["utilization"]
                    self.label(f"{LIMIT_NAMES.get(key, key)}   {pct:.0f}%" + (f"  · {age}" if age else ""),
                               9, FG, bold=True)
                    self.bar(pct)
                    reset = fmt_reset(v.get("resets_at"))
                    if reset:
                        self.label(reset, 8, DIM, pady=(0, 4))

        loc = d["local"]
        b = loc["block"]
        self.label("로컬 토큰 (Claude Code 로그)", 8, DIM, pady=(4, 0))
        if b["active"]:
            end = datetime.fromisoformat(b["end"]).astimezone()
            self.label(f"현재 5h 블록  {fmt_tokens(b['total'])}  · 출력 {fmt_tokens(b['output'])}  (~{end:%H:%M})")
        else:
            self.label("현재 5h 블록  사용 없음", color=DIM)
        t, w = loc["today"], loc["week"]
        self.label(f"오늘  {fmt_tokens(t['total'])}  · 메시지 {t['messages']}")
        self.label(f"7일   {fmt_tokens(w['total'])}  · 메시지 {w['messages']}")
        self.label(f"업데이트 {d['updated']:%H:%M:%S}", 7, DIM, pady=(6, 0))

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    Widget().run()
