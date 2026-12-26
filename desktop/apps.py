"""Apps for background jobs: the same eyes and hands as hands.py, in a second copy that can never take the screen.

The copy has its own window, list of elements and task, so a job and Pookie's own request never mix. Everything that would act on whatever is in
front (real mouse, real keys, bringing a window forward) is cut out: if a step can't be done behind the other windows, it fails instead."""
import importlib.util
import re
import subprocess
import threading
import time
from pathlib import Path

import hands

u32 = hands.u32
FLAT = 0x10 | 0x1 | 0x2  # don't activate, size or move
ONE = threading.Lock()  # one job at a time works in apps
NOT_HERE = re.compile(r"claude|terminal|powershell|command|uninstall|registry|settings|control panel|security|defender|wallet|bank|password|authenticator|task manager|remote desktop|"
                      r"brave|chrome|edge|firefox|opera|friday|phone link|run\b|visual studio|\bcode\b|python|node\.js|git ", re.I)


class OnScreen(ValueError):
    def __init__(self, *_a, **_k):
        super().__init__("That can't be done behind the other windows. Try another button or box, or leave it for Pookie under Needs you.")


def _never(*_a, **_k):
    raise OnScreen


class _Quiet32:
    """Windows itself, minus everything that presses real keys, moves the real mouse or brings a window forward."""
    CUT = {"keybd_event", "mouse_event", "SendInput", "SetForegroundWindow", "SetCursorPos", "BringWindowToTop", "SwitchToThisWindow", "SetFocus", "SetActiveWindow"}

    def __getattr__(self, name):
        return _never if name in self.CUT else getattr(u32, name)


def _copy():
    spec = importlib.util.spec_from_file_location("hands_behind", Path(hands.__file__))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for name in ("Blocked", "NeedsYes", "Busy", "Unsure", "_room", "_heavy"):
        setattr(m, name, getattr(hands, name))
    m.u32 = _Quiet32()
    for name in ("_input", "_combo", "_press_mouse", "press_keys", "switch_window", "open_app", "open_url", "search_web", "_wait_new", "adopt", "begin"):
        setattr(m, name, _never)

    def give_back(hwnd):
        """The only window that may come forward is the one Pookie was in, when the job's own window jumped in front of it."""
        if m._task and hwnd == m._task["hwnd"]:
            raise OnScreen
        keep = hands._last_hwnd
        hands._focus(hwnd)
        hands._last_hwnd = keep
        return False
    m._focus = give_back
    return m


class Apps:
    def __init__(self, goal, check=lambda: None):
        self.goal, self.check, self.h, self.mine, self.name, self.typed_in, self.held, self.wrote = goal, check, None, False, "", None, False, []

    @property
    def hwnd(self):
        return self.h._task["hwnd"] if self.h and self.h._task and u32.IsWindow(self.h._task["hwnd"]) else 0

    # ---- windows ----
    def open(self, name):
        app = hands.find_app(str(name))
        if not app:
            raise ValueError(f"There's no app called {name} on this PC.")
        if NOT_HERE.search(app) or hands.PRIVATE.search(app) or hands.privacy.match(app):
            raise hands.Blocked(f"I don't use {app} in the background. For websites use open_url")
        if not self.held:
            if not ONE.acquire(timeout=0.1):
                raise ValueError("Another job is using apps right now. Do something else first, then try again.")
            self.held = True
        self.h = self.h or _copy()
        want = re.sub(r"\W+", "", app.lower())
        front = u32.GetForegroundWindow()
        already = [w for w in hands.windows() if self._fits(w, want)]
        free = [w for w in already if w[0] != front]
        if already and not free:
            raise ValueError(f"Pookie is using {app} right now. Do another step first, or finish without it.")
        if free:
            hwnd, self.mine = free[0][0], False
            if u32.IsIconic(hwnd):
                u32.ShowWindow(hwnd, 4)
        else:
            had = {w[0] for w in hands.windows()}
            subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + hands.load_apps()[app]])
            hwnd, end = 0, time.time() + 15
            while not hwnd and time.time() < end:
                self.check()
                time.sleep(0.04)
                new = [w for w in hands.windows() if w[0] not in had]
                hwnd = next((w[0] for w in new if self._fits(w, want)), 0)
            if not hwnd:
                raise ValueError(f"{app} didn't open.")
            self.mine = True
        self._back(hwnd, front)
        end = time.time() + 3
        while self.mine and time.time() < end:  # apps push themselves forward again while they finish loading
            self._back(hwnd, front)
            if time.time() > end - 2 and self.h._count(hwnd) > 12:
                break
            time.sleep(0.05)
        self.h._guard(hwnd)
        self.h._task, self.name = {"hwnd": hwnd, "title": self.h._plain(hwnd), "said": "goal: " + self.goal, "mouse": None}, app
        self.h._elements, self.typed_in, self.wrote = [], None, []
        return f"{app} is open behind the other windows." + ("" if self.mine else " It was already open, so there may be work of Pookie's in it: don't replace anything.")

    @staticmethod
    def _fits(w, want):
        title, exe = re.sub(r"\W+", "", w[1].lower()), w[2].removesuffix(".exe")
        return bool(want) and (title.endswith(want) or title.startswith(want) or exe == want)

    @staticmethod
    def _back(hwnd, front):
        """Behind everything, with Pookie's window in front again. If that one is gone, the next one down."""
        u32.SetWindowPos(hands.wintypes.HWND(hwnd), hands.wintypes.HWND(1), 0, 0, 0, 0, FLAT)  # 1 = the bottom
        if u32.GetForegroundWindow() != hwnd:
            return
        if not front or not u32.IsWindow(front) or not u32.IsWindowVisible(front):
            front = next((w[0] for w in hands.windows() if w[0] != hwnd and not u32.IsIconic(w[0])), 0)
        if front:
            keep = hands._last_hwnd
            hands._focus(front)
            hands._last_hwnd = keep

    def _ready(self):
        """Before every step: the window is still there, and Pookie isn't in it."""
        if not self.hwnd:
            raise ValueError("No app is open for this job. Open one first.")
        end = time.time() + 45
        while u32.GetForegroundWindow() == self.hwnd or (hands._task or {}).get("hwnd") == self.hwnd:
            self.check()
            if time.time() > end:
                raise ValueError(f"Pookie is using {self.name} right now. Do another step first, or finish without it.")
            time.sleep(0.5)
        return self.h

    def _stay(self, do):
        """Do one step, and put the window back the moment it jumps forward because of it."""
        front, hwnd, over = u32.GetForegroundWindow(), self.hwnd, threading.Event()

        def watch():
            while not over.is_set():
                if u32.GetForegroundWindow() == hwnd:
                    self._back(hwnd, front)
                over.wait(0.005)
        t = threading.Thread(target=watch, daemon=True)
        t.start()
        style = u32.GetWindowLongW(hwnd, -20)
        u32.SetWindowLongW(hwnd, -20, style | 0x08000000)  # "don't come forward", only for this moment: Pookie must still be able to click into it later
        try:
            return do()
        finally:
            time.sleep(0.25)
            u32.SetWindowLongW(hwnd, -20, style & ~0x08000000)
            over.set()
            t.join(2)

    # ---- steps ----
    def see(self):
        h = self._ready()
        h._task["title"] = h._plain(self.hwnd)
        return h.see(1800)

    def look(self):
        return self._ready().picture()

    def click(self, element=None, name="", yes=False):
        h, want = self._ready(), hands._plainly(str(name or ""))
        if not isinstance(element, int) or not 0 <= element < len(h._elements) or want and want not in hands._plainly(h._elements[element]["name"]) and hands._plainly(h._elements[element]["name"]) not in want:
            if not want:
                raise ValueError("Say which button: its number from see, and its name.")
            try:
                return self._stay(lambda: h.click_named(name, yes=yes))  # the number and the name disagree: the name is what was meant
            except hands.Unsure:
                raise ValueError(f'I can\'t tell which one is "{str(name)[:40]}". Use see, then give its number.') from None
        return self._stay(lambda: h.click(element, yes=yes))

    def type_text(self, text, element=None, clear=False):
        h, text = self._ready(), str(text)[:3000]
        if not isinstance(element, int):
            boxes = [i for i, e in enumerate(h._elements) if e["kind"] == "edit"]
            if len(boxes) != 1:
                raise ValueError("Give the number of the text box, from see.")
            element = boxes[0]
        e = h._element(element, quiet=True)
        if e["secret"] or hands.SECRET_FIELD.search(e["name"]):
            raise hands.Blocked("I don't type passwords, codes or card numbers")
        if e["kind"] not in ("edit", "combo", "document"):
            raise ValueError(f'Element {element} is a {e["kind"]}, not a text box.')
        if hands.ADDRESS_BAR.search(e["name"]):
            raise ValueError("Use open_url or search_web for websites.")
        now = self._value(e)
        if now.strip() and clear and not self.mine and not hands.SEARCH_BOX.search(e["name"]):
            raise hands.Blocked("there's already text of Pookie's in there, so I won't replace it")
        whole = text if clear or not now.strip() else now + text
        if text not in self.wrote:
            self.wrote.append(text)
        h._task["typed"] = " / ".join(self.wrote)[-400:]  # the read-back before a send has to show all of it
        if self._stay(lambda: h._quiet(e, whole) or self._replace(e, text, clear) or self._same(self._value(e), whole)):
            self.typed_in = e
            return "Typed it."
        raise OnScreen

    @staticmethod
    def _same(a, b):
        return bool(b.strip()) and " ".join(a.split()) == " ".join(b.split())

    @staticmethod
    def _value(e):
        hands._com()
        c = hands.auto.Control.CreateControlFromElement(e["el"])
        for pid, get in ((hands.auto.PatternId.ValuePattern, lambda p: p.Value), (hands.auto.PatternId.TextPattern, lambda p: p.DocumentRange.GetText(20000))):
            try:
                p = c.GetPattern(pid)
                if p:
                    return get(p) or ""
            except Exception:
                continue
        return ""

    def _replace(self, e, text, clear):
        """Classic text boxes take text as a message, straight to the box itself."""
        box = self._box(e)
        if not box:
            return False
        before = self._value(e)
        u32.SendMessageTimeoutW.argtypes = None
        done = hands.ctypes.c_size_t()
        for msg, w, l in ((0xB1, 0 if clear else 2**31 - 1, -1 if clear else 2**31 - 1), (0xC2, 1, hands.ctypes.c_wchar_p(text.replace("\r", "").replace("\n", "\r\n")))):
            l = hands.wintypes.LPARAM(l) if isinstance(l, int) else l
            if not u32.SendMessageTimeoutW(hands.wintypes.HWND(box), msg, hands.wintypes.WPARAM(w), l, 2, 3000, hands.ctypes.byref(done)):
                return False
        time.sleep(0.1)
        return self._same(self._value(e), text if clear else before + text)

    def _box(self, e):
        try:
            box = e["el"].CurrentNativeWindowHandle
        except Exception:
            return 0
        name = hands.ctypes.create_unicode_buffer(64)
        u32.GetClassNameW(hands.wintypes.HWND(box or 0), name, 64)
        return box if box and box != self.hwnd and re.search(r"edit", name.value, re.I) else 0

    def enter(self, yes=False):
        """Enter in the box that was just filled in, and nowhere else."""
        h, e = self._ready(), self.typed_in
        box = e and self._box(e)
        if not box:
            raise OnScreen
        if not yes and hands.OUTBOX.search(h._title(self.hwnd) + " " + self.name) and not hands.SEARCH_BOX.search(e["name"]):
            raise hands.NeedsYes(h._readback())
        for msg in (0x100, 0x101):
            u32.PostMessageW(hands.wintypes.HWND(box), msg, hands.wintypes.WPARAM(13), hands.wintypes.LPARAM(0x1C0001 | (0xC0000000 if msg == 0x101 else 0)))
        return "Pressed Enter."

    def scroll(self, direction="down"):
        return self._ready().scroll("up" if direction == "up" else "down", 6)

    # ---- for Pookie ----
    def show(self):
        hands._focus(self.hwnd)

    def hide(self):
        if self.hwnd:
            u32.SetWindowPos(hands.wintypes.HWND(self.hwnd), hands.wintypes.HWND(1), 0, 0, 0, 0, FLAT)

    def finish(self):
        if self.held:
            self.held = False
            ONE.release()
