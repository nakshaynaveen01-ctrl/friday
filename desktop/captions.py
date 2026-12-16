"""Words that float next to the blob: no box, each one drifting in at the moment Friday says it."""
import ctypes
import time
import tkinter as tk
from ctypes import wintypes

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

W, H, PAD = 560, 230, 22
BIG, SMALL = ImageFont.truetype("seguisb.ttf", 27), ImageFont.truetype("seguisb.ttf", 17)
LINE = 37


class _Header(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("w", wintypes.LONG), ("h", wintypes.LONG), ("planes", wintypes.WORD), ("bits", wintypes.WORD),
                ("rest", wintypes.DWORD * 6)]


class Layer:
    """Draws see-through pictures onto a window (Windows calls this a layered window)."""

    def __init__(self, win, w, h, focus=False):
        u, g, H_, P, D = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD
        u.GetParent.argtypes, u.GetParent.restype = [H_], H_
        u.GetWindowLongW.argtypes = [H_, ctypes.c_int]
        u.SetWindowLongW.argtypes = [H_, ctypes.c_int, ctypes.c_long]
        g.CreateCompatibleDC.argtypes, g.CreateCompatibleDC.restype = [H_], H_
        g.SelectObject.argtypes, g.SelectObject.restype = [H_, H_], H_
        g.CreateDIBSection.argtypes, g.CreateDIBSection.restype = [H_, P, wintypes.UINT, P, H_, D], H_
        u.UpdateLayeredWindow.argtypes = [H_, H_, P, P, H_, P, D, P, D]
        self.u, self.w, self.h = u, w, h
        win.update()
        # layered, no taskbar button, and (unless it takes typing) never takes focus from the app you're in
        self.win, self.hwnd, self.style = win, 0, 0x80000 | 0x80 | (0 if focus else 0x8000000)
        self.dc, self.bits = g.CreateCompatibleDC(None), ctypes.c_void_p()
        head = _Header(40, w, -h, 1, 32)
        g.SelectObject(self.dc, g.CreateDIBSection(self.dc, ctypes.byref(head), 0, ctypes.byref(self.bits), None, 0))

    def _ready(self):
        """Tk quietly swaps the real window when it is shown or raised, and the new one is a plain solid box until it is told otherwise."""
        hwnd = self.u.GetParent(self.win.winfo_id())
        now = self.u.GetWindowLongW(hwnd, -20)
        fresh = hwnd != self.hwnd or now & self.style != self.style
        if fresh:
            self.hwnd = hwnd
            self.u.SetWindowLongW(hwnd, -20, now & ~0x80000)
            self.u.SetWindowLongW(hwnd, -20, now | self.style)
        return fresh

    def blank(self):
        """Nothing to see, and clicks go straight through. Used instead of hiding the window, which would make Tk swap it."""
        self.show(bytes(self.w * self.h * 4))

    def show(self, data):
        self._ready()
        ctypes.memmove(self.bits, data, len(data))
        size, zero, blend = wintypes.SIZE(self.w, self.h), wintypes.POINT(0, 0), (ctypes.c_ubyte * 4)(0, 0, 255, 1)
        self.u.UpdateLayeredWindow(self.hwnd, None, None, ctypes.byref(size), self.dc, ctypes.byref(zero), 0, ctypes.byref(blend), 2)


def pack(img):
    r, g, b, a = img.split()
    return Image.merge("RGBA", [ImageChops.multiply(x, a) for x in (b, g, r)] + [a]).tobytes()


def word_picture(text, font, color):
    """Coloured text on its own soft shadow, so it reads on white pages and dark videos alike."""
    w, p = int(font.getlength(text)) + 1, 12
    shade = Image.new("L", (w + 2 * p, LINE + 2 * p))
    ImageDraw.Draw(shade).text((p, p), text, font=font, fill=255, stroke_width=1, stroke_fill=255)
    soft = shade.filter(ImageFilter.GaussianBlur(5)).point(lambda v: min(int(v * 1.9), 215))
    tight = shade.filter(ImageFilter.GaussianBlur(1.2)).point(lambda v: min(int(v * 0.95), 215))
    out = Image.new("RGBA", shade.size, (8, 6, 18, 0))
    out.putalpha(ImageChops.lighter(soft, tight))
    ImageDraw.Draw(out).text((p, p), text, font=font, fill=(*color, 255))
    return out


class Captions:
    WHITE = (255, 255, 255)

    def __init__(self, root, on_yes_no, on_typed):
        self.win = tk.Toplevel(root)
        self.win.title("Friday words")
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.geometry(f"{W}x{H}+0+0")
        self.layer = Layer(self.win, W, H, focus=True)
        self.on_yes_no, self.on_typed = on_yes_no, on_typed
        self.words, self.sub, self.sub_born, self.ask, self.typing, self.until = [], "", 0.0, False, None, 0.0
        self.right, self.cache, self.last, self.shown, self.spots = True, {}, None, True, {}
        self.win.bind("<Button-1>", self._click)
        self.win.bind("<Key>", self._key)
        self.layer.blank()

    # ---- what to show ----
    def say(self, words, begins, secs, fresh=True):
        """words: [(second, word)], each appearing at begins + second."""
        self.words = ([] if fresh else self.words) + [(begins + t, w) for t, w in words]
        self.until = (self.words[-1][0] if self.words else begins) + secs
        self.typing = None

    def status(self, text, secs):
        if text != self.sub:
            self.sub, self.sub_born = text, time.time()
        self.until = max(self.until, time.time() + secs)

    def type_here(self):
        self.words, self.typing, self.ask = [], "", False
        self.status("Talk, or type and press Enter", 0)
        self.until = time.time() + 25
        self.win.focus_force()

    def clear(self):
        self.words, self.sub, self.typing, self.ask, self.until = [], "", None, False, 0.0

    # ---- typing and buttons ----
    def _key(self, e):
        if self.typing is None:
            return
        if e.keysym == "Return":
            text, self.typing = self.typing.strip(), None
            if text:
                self.on_typed(text)
            else:
                self.clear()
        elif e.keysym == "Escape":
            self.clear()
        elif e.keysym == "BackSpace":
            self.typing = self.typing[:-1]
        elif e.state & 4 and e.keysym.lower() == "v":
            try:
                self.typing += self.win.clipboard_get()[:300].replace("\n", " ")
            except tk.TclError:
                pass
        elif e.char and e.char.isprintable():
            self.typing += e.char
        self.until = time.time() + 25

    def _click(self, e):
        for name, (l, t, r, b) in self.spots.items():
            if self.ask and l <= e.x <= r and t <= e.y <= b:
                self.on_yes_no(name == "Yes")

    # ---- drawing ----
    def place(self, x, y, size, screen_h):
        """Beside the blob: to its left, or to its right when the blob is near the left edge."""
        self.right = x > W - 60
        self.win.geometry(f"+{x - W + 18 if self.right else x + size - 18}+{max(0, min(y + size // 2 - H // 2, screen_h - H - 40))}")

    def _word(self, text, font, color):
        key = (text, font is BIG, color)
        if key not in self.cache:
            if len(self.cache) > 250:
                self.cache.clear()
            self.cache[key] = word_picture(text, font, color)
        return self.cache[key]

    def _lines(self, words):
        lines, line, x, space = [], [], 0, BIG.getlength(" ")
        for born, w in words:
            n = BIG.getlength(w)
            if line and x + n > W - 2 * PAD:
                lines.append((line, x - space))
                line, x = [], 0
            line.append((born, w, x))
            x += n + space
        return lines + ([(line, x - space)] if line else [])

    def draw(self, tint):
        now = time.time()
        if self.until and now > self.until + 0.4:
            self.clear()
        alive = bool(self.words or self.sub or self.typing is not None)
        if alive != self.shown:
            self.shown = alive
            if not alive:
                self.layer.blank()
        if not alive:
            self.last = None
            return
        out = min(max((self.until + 0.4 - now) / 0.4, 0), 1) if self.until else 1.0
        words = self.words
        if self.typing is not None:
            caret = "|" if int(now * 2) % 2 else " "
            words = [(0, w) for w in (self.typing + caret).split(" ") if w] or [(0, " ")]
        lines = [x for x in self._lines(words) if x[0][0][0] <= now][-4:]  # only lines she has started; the oldest float away
        moving = any(now - b < 0.3 for ln, _ in lines for b, *_ in ln) or now - self.sub_born < 0.3 or out < 1
        key = (tuple((b, w) for ln, _ in lines for b, w, _ in ln if b <= now), self.sub, self.ask, self.right, tint if self.sub else 0)
        if key == self.last and not moving and not self.layer._ready():
            return
        self.last = key
        img = Image.new("RGBA", (W, H))
        rows = len(lines) + (0.75 if self.sub else 0) + (1.1 if self.ask else 0)
        y = (H - rows * LINE) / 2
        for n, (line, width) in enumerate(lines):
            x0 = W - PAD - width if self.right else PAD
            fade = 0.45 if len(lines) == 4 and n == 0 else 1.0
            for born, w, x in line:
                age = min(max((now - born) / 0.22, 0), 1) if born else 1
                if age > 0:
                    ease = 1 - (1 - age) ** 3
                    self._stamp(img, self._word(w, BIG, self.WHITE), x0 + x, y + 9 * (1 - ease), ease * fade * out)
            y += LINE
        if self.sub:
            x0 = W - PAD - SMALL.getlength(self.sub) if self.right else PAD
            self._stamp(img, self._word(self.sub, SMALL, tint), x0, y + 2, min((now - self.sub_born) / 0.25, 1) * out)
            y += 0.75 * LINE
        self.spots = {}
        if self.ask:
            gap, x = 34, W - PAD - BIG.getlength("Yes") - 34 - BIG.getlength("No") if self.right else PAD
            for name, color in (("Yes", (90, 255, 190)), ("No", (255, 140, 160))):
                self._stamp(img, self._word(name, BIG, color), x, y + 3, out)
                n = BIG.getlength(name)
                self.spots[name] = (x - 12, y - 8, x + n + 12, y + LINE + 12)
                x += n + gap
        self.layer.show(pack(img))

    @staticmethod
    def _stamp(img, pic, x, y, strength):
        if strength < 0.995:
            pic = pic.copy()
            pic.putalpha(pic.getchannel("A").point(lambda v: int(v * max(strength, 0))))
        x, y = int(x) - 12, int(y) - 12
        box = (max(-x, 0), max(-y, 0))
        img.alpha_composite(pic, (max(x, 0), max(y, 0)), box)
