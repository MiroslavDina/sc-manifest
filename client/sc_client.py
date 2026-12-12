#!/usr/bin/env python3
"""
SC Manifest klient (Windows) - odfotí oblasť s kontraktom v Star Citizen a pošle ju na server.

Hotkeys (menia sa v config.json):
  F8   sken oznacenej oblasti a ROVNO odoslanie (novy list, alebo aktualizacia postupu doruceni)
  F7   zmazat posledny odoslany list z Discordu
  F9   znova oznacit oblast
  F10  skryt/zobrazit ramik
  Ctrl+Shift+Q  koniec

Hra musi bezat v rezime Windowed/Borderless, inak overlay nad hrou neuvidis.
"""
import argparse
import base64
import io
import json
import logging
import os
import queue
import sys
import threading
import time
from pathlib import Path

APP_NAME = "SCManifest"
VERSION = "2.2"
CODE_PREFIX = "SCM1-"

DEFAULTS = {
    "server_url": "",
    "api_token": "",
    "name": "",
    "hotkey_scan": "f8",
    "hotkey_cancel": "f7",
    "hotkey_select_region": "f9",
    "hotkey_toggle_frame": "f10",
    "hotkey_quit": "ctrl+shift+q",
    "region": None,
    "show_frame": False,
}


def _config_path():
    """config.json next to the program (portable/dev), otherwise %APPDATA%\\SCManifest."""
    base = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    local = base / "config.json"
    appdata = os.environ.get("APPDATA")
    if local.exists() or sys.platform != "win32" or not appdata:
        return local
    d = Path(appdata) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d / "config.json"


CONFIG_PATH = _config_path()
LOG_PATH = CONFIG_PATH.with_name("client.log")


def decode_code(code):
    """'SCM1-<base64url(json)>' -> (server_url, api_token). Also accepts a pasted config.json."""
    code = code.strip()
    if code.startswith("{"):
        d = json.loads(code)
        return d["server_url"].rstrip("/"), d["api_token"]
    if not code.startswith(CODE_PREFIX):
        raise ValueError("Kód musí začínať na SCM1-")
    body = code[len(CODE_PREFIX):].strip()
    d = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    return d["u"].rstrip("/"), d["t"]


def load_config():
    """Returns the saved config, or None when the client is not paired yet."""
    if not CONFIG_PATH.exists():
        return None
    try:
        cfg = dict(DEFAULTS)
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    except json.JSONDecodeError:
        return None
    if not cfg["server_url"] or not cfg["api_token"]:
        return None
    cfg["server_url"] = cfg["server_url"].rstrip("/")
    return cfg


def save_config(cfg):
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def pair_dialog():
    """First-run window: the player pastes the pairing code. Returns a saved config or None."""
    import tkinter as tk
    from tkinter import messagebox
    import requests

    out = {}
    root = tk.Tk()
    root.title("SC Manifest – prvé spustenie")
    root.resizable(False, False)
    tk.Label(root, text="Vlož kód pripojenia, ktorý ti dal správca servera:", padx=18, pady=10,
             font=("Segoe UI", 10)).pack()
    entry = tk.Entry(root, width=64, font=("Consolas", 10))
    entry.pack(padx=18)
    entry.focus_set()
    tk.Label(root, text="Kód začína na SCM1-  (Ctrl+V vloží zo schránky)", fg="#666", pady=4).pack()

    def connect():
        try:
            url, token = decode_code(entry.get())
            r = requests.get(url + "/api/me", headers={"Authorization": "Bearer " + token}, timeout=10)
            if r.status_code == 401:
                raise ValueError("Server kód nepozná (neplatný alebo zrušený token).")
            r.raise_for_status()
            cfg = dict(DEFAULTS)
            cfg.update({"server_url": url, "api_token": token, "name": r.json().get("name", "")})
            save_config(cfg)
            out["cfg"] = cfg
            root.destroy()
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("SC Manifest", f"Pripojenie sa nepodarilo:\n{e}")

    tk.Button(root, text="Pripojiť", width=14, command=connect).pack(pady=(4, 14))
    root.bind("<Return>", lambda e: connect())
    root.mainloop()
    return out.get("cfg")


def fatal(msg):
    """Show an error even when there is no console (windowed .exe)."""
    logging.error(msg)
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("SC Manifest", msg + f"\n\nLog: {LOG_PATH}")
        r.destroy()
    except Exception:  # noqa: BLE001
        print(msg, file=sys.stderr)
    sys.exit(1)


def single_instance():
    """Only one copy at a time (two copies would both react to F8)."""
    if sys.platform != "win32":
        return True
    import ctypes
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\SCManifestClient")
    return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def api(cfg, path, **kw):
    import requests
    kw.setdefault("timeout", 60)
    return requests.post(cfg["server_url"] + path, headers={"Authorization": "Bearer " + cfg["api_token"]}, **kw)


def err_text(r):
    try:
        d = r.json()
        if "warnings" in d:
            return d["warnings"] + ["Skús oblasť zväčšiť (F9) a mať kontrakt otvorený celý."]
        return [str(d.get("detail", r.status_code))]
    except Exception:  # noqa: BLE001
        return [f"Server vrátil chybu {r.status_code}"]


def grab(region):
    import mss
    from PIL import Image
    l, t, w, h = region
    with mss.mss() as s:
        shot = s.grab({"left": int(l), "top": int(t), "width": int(w), "height": int(h)})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def to_png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False)
    return buf.getvalue()


class App:
    CYAN, GREEN, RED, YELLOW = "#37c8ff", "#43e08a", "#ff5c5c", "#ffd166"

    def __init__(self, cfg):
        import tkinter as tk
        self.tk, self.cfg = tk, cfg
        self.q = queue.Queue()
        self.frame_visible = bool(cfg.get("show_frame", False))
        self.frame_until = 0.0          # rámik sa na chvíľu ukáže po uložení oblasti
        self.panel = None
        self.busy = False

        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.sw, self.sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{self.sw}x{self.sh}+0+0")
        self.key = "#010203"
        self.root.config(bg=self.key)
        self.root.attributes("-transparentcolor", self.key)
        self.canvas = tk.Canvas(self.root, width=self.sw, height=self.sh, bg=self.key, highlightthickness=0)
        self.canvas.pack()
        self._click_through()
        self.root.after(100, self._poll)

    def _click_through(self):
        if sys.platform != "win32":
            return
        import ctypes
        self.root.update_idletasks()
        u = ctypes.windll.user32
        hwnd = u.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        style = u.GetWindowLongW(hwnd, -20)
        u.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x80 | 0x08000000)

    # ---------------------------------------------------------------- kreslenie
    def redraw(self):
        c = self.canvas
        c.delete("all")
        region = self.cfg.get("region")
        if region and (self.frame_visible or time.time() < self.frame_until):
            l, t, w, h = region
            c.create_rectangle(l - 3, t - 3, l + w + 3, t + h + 3, outline=self.CYAN, width=2)
            c.create_text(l, t - 10, anchor="sw", fill=self.CYAN, font=("Segoe UI", 9, "bold"),
                          text=f"SC MANIFEST  •  {self.cfg['hotkey_scan'].upper()} = sken")
        if self.panel:
            lines, color, until = self.panel
            if time.time() > until:
                self.panel = None
            else:
                tid = c.create_text(self.sw // 2, 50, text="\n".join(lines), fill="#e8f6ff",
                                    font=("Segoe UI", 11), anchor="n", justify="left")
                b = c.bbox(tid)
                rect = c.create_rectangle(b[0] - 14, b[1] - 10, b[2] + 14, b[3] + 10,
                                          fill="#0b1620", outline=color, width=2)
                c.tag_lower(rect, tid)

    def show(self, lines, color=None, secs=4):
        self.panel = (lines, color or self.CYAN, time.time() + secs)
        self.redraw()

    # ---------------------------------------------------------------- vyber oblasti
    def select_region(self):
        tk = self.tk
        top = tk.Toplevel(self.root)
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.attributes("-alpha", 0.30)
        top.geometry(f"{self.sw}x{self.sh}+0+0")
        top.config(cursor="crosshair", bg="black")
        cv = tk.Canvas(top, bg="black", highlightthickness=0)
        cv.pack(fill="both", expand=True)
        cv.create_text(self.sw // 2, 60, fill="white", font=("Segoe UI", 16, "bold"),
                       text="Ťahaj myšou cez pravú časť kontraktu (Esc = zrušiť)")
        st = {}

        def down(e):
            st["x0"], st["y0"] = e.x_root, e.y_root
            st["r"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline=self.CYAN, width=3)

        def move(e):
            if "r" in st:
                cv.coords(st["r"], st["x0"], st["y0"], e.x_root, e.y_root)

        def up(e):
            if "x0" not in st:
                return
            l, t = min(st["x0"], e.x_root), min(st["y0"], e.y_root)
            w, h = abs(e.x_root - st["x0"]), abs(e.y_root - st["y0"])
            top.destroy()
            if w > 50 and h > 50:
                self.cfg["region"] = [int(l), int(t), int(w), int(h)]
                save_config(self.cfg)
                self.frame_until = time.time() + 4
                self.show([f"Oblasť uložená: {w}×{h}px"], self.GREEN, 3)
            self.redraw()

        top.bind("<ButtonPress-1>", down)
        top.bind("<B1-Motion>", move)
        top.bind("<ButtonRelease-1>", up)
        top.bind("<Escape>", lambda e: top.destroy())
        top.focus_force()

    # ---------------------------------------------------------------- hotkeys
    def register_hotkeys(self):
        import keyboard
        c = self.cfg
        for key, cmd in (("hotkey_scan", "scan"), ("hotkey_cancel", "cancel"), ("hotkey_select_region", "region"),
                         ("hotkey_toggle_frame", "frame"), ("hotkey_quit", "quit")):
            keyboard.add_hotkey(c[key], lambda cmd=cmd: self.q.put(cmd))

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if isinstance(msg, tuple):
                    if msg[0] == "show":
                        self.show(*msg[1:])
                    elif msg[0] == "done":
                        self.busy = False
                else:
                    self._handle(msg)
        except queue.Empty:
            pass
        self.redraw()
        self.root.after(150, self._poll)

    def _handle(self, cmd):
        if cmd == "quit":
            self.root.quit()
        elif cmd == "frame":
            self.frame_visible = not self.frame_visible
            self.cfg["show_frame"] = self.frame_visible
            save_config(self.cfg)
        elif cmd == "region":
            self.panel = None
            self.select_region()
        elif cmd == "cancel":
            if self.busy:
                return
            self.busy = True
            threading.Thread(target=self._undo_worker, daemon=True).start()
        elif cmd == "scan":
            if self.busy:
                return
            if not self.cfg.get("region"):
                self.select_region()
                return
            self.busy = True
            self.panel = None          # panel nesmie byt v zachytenej oblasti
            self.redraw()
            self.root.update_idletasks()
            threading.Thread(target=self._scan_worker, daemon=True).start()

    # ---------------------------------------------------------------- siet
    def _scan_worker(self):
        try:
            time.sleep(0.2)
            png = to_png(grab(self.cfg["region"]))
            self.q.put(("show", ["Čítam kontrakt…"], self.CYAN, 60))
            r = api(self.cfg, "/api/scan", files={"file": ("contract.png", png, "image/png")})
            if r.status_code != 200:
                self.q.put(("show", ["Nepodarilo sa:"] + err_text(r), self.RED, 7))
            else:
                d = r.json()
                head = "✔ Nový prepravný list odoslaný" if d["action"] == "posted" else "✔ Postup aktualizovaný"
                if d.get("completed"):
                    head += " — kontrakt splnený"
                self.q.put(("show", [head, ""] + d["summary"] +
                            ["", f"{self.cfg['hotkey_cancel'].upper()} = zmazať z Discordu"],
                            self.GREEN, 6))
        except Exception as e:  # noqa: BLE001
            self.q.put(("show", [f"Server nedostupný: {e}"], self.RED, 7))
        self.q.put(("done",))

    def _undo_worker(self):
        try:
            r = api(self.cfg, "/api/undo", timeout=30)
            if r.status_code == 200:
                self.q.put(("show", ["Posledný prepravný list zmazaný z Discordu."], self.YELLOW, 3))
            else:
                self.q.put(("show", ["Zmazanie zlyhalo:"] + err_text(r), self.RED, 5))
        except Exception as e:  # noqa: BLE001
            self.q.put(("show", [f"Server nedostupný: {e}"], self.RED, 7))
        self.q.put(("done",))

    def run(self):
        self.register_hotkeys()
        if not self.cfg.get("region"):
            self.root.after(500, self.select_region)
        else:
            k = self.cfg
            who = f" ({k['name']})" if k.get("name") else ""
            self.show([f"SC Manifest beží{who}",
                       f"{k['hotkey_scan'].upper()} = sken kontraktu   {k['hotkey_cancel'].upper()} = zmazať posledný list",
                       f"{k['hotkey_select_region'].upper()} = zmeniť oblasť   {k['hotkey_toggle_frame'].upper()} = rámik   "
                       f"{k['hotkey_quit'].upper()} = ukončiť"], self.CYAN, 9)
        self.root.mainloop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", help="Test without the game: send a screenshot file (it IS posted to Discord)")
    ap.add_argument("--test-overlay", action="store_true", help="Show a sample card in OBS")
    ap.add_argument("--reset", action="store_true", help="Forget the pairing and ask for a new code")
    args = ap.parse_args()
    logging.basicConfig(filename=LOG_PATH, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.reset and CONFIG_PATH.exists():
        CONFIG_PATH.unlink()
    cfg = load_config()

    if args.test_overlay or args.image:
        if not cfg:
            sys.exit("Klient nie je spárovaný. Spusti ho bez parametrov a vlož kód.")
        if args.test_overlay:
            r = api(cfg, "/api/test", timeout=15)
            print("Vzorová karta odoslaná do OBS." if r.status_code == 200 else err_text(r))
            return
        with open(args.image, "rb") as f:
            r = api(cfg, "/api/scan", files={"file": ("c.png", f, "image/png")})
        print(("(odoslané: " + r.json()["action"] + ")\n" + "\n".join(r.json()["summary"])) if r.status_code == 200 else err_text(r))
        return

    if not single_instance():
        fatal("SC Manifest už beží (hľadaj ho v pozadí). Ukončíš ho klávesmi Ctrl+Shift+Q.")
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)   # exact pixels = same coordinates as mss
        except Exception:  # noqa: BLE001
            ctypes.windll.user32.SetProcessDPIAware()
    try:
        cfg = cfg or pair_dialog()
        if not cfg:
            return                                           # window closed without pairing
        logging.info("started v%s for %s", VERSION, cfg.get("name"))
        App(cfg).run()
    except Exception as e:  # noqa: BLE001
        logging.exception("fatal")
        fatal(f"Neočakávaná chyba: {e}")


if __name__ == "__main__":
    main()
