"""A small bar just above the orb: your words appear live while you speak, and a status line says what Friday is doing.
It sits on top of other windows, never takes focus and lets every click pass straight through. Your words fade 3 seconds after you stop."""
import ctypes
import time
import tkinter as tk

BG, FG, DIM, EDGE = "#15171c", "#f4f4f5", "#9ca3af", "#2a2d35"
FADE = 3.0
STATUS = {"listening": "Listening", "thinking": "Thinking", "speaking": "Speaking"}


def status_text(state, doing):
    """The status line for the orb's state, or "" when Friday is idle."""
    if state == "working":
        return "Doing: " + (doing or "working")[:60]
    return STATUS.get(state, "")


def visible(now, words_at, has_words, status, status_at):
    """(show the words?, show the status?, opacity 0..1). Words fade out 3 s after the last one; the status shows while Friday is busy and 3 s after."""
    words = has_words and now - words_at < FADE
    stat = bool(status) or now - status_at < FADE
    if not (words or stat):
        return False, False, 0.0
    last = max(words_at if words else 0.0, now if status else status_at)
    left = FADE - (now - last)
    return words, stat, 1.0 if left > 0.6 else max(left / 0.6, 0.0)


class LiveBar:
    def __init__(self, root):
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=EDGE, padx=1, pady=1)
        self.inner = tk.Frame(self.win, bg=BG, padx=12, pady=7)
        self.inner.pack()
        self.words = tk.Label(self.inner, text="", fg=FG, bg=BG, font=("Segoe UI", 12), wraplength=440, justify="left", anchor="w")
        self.status = tk.Label(self.inner, text="", fg=DIM, bg=BG, font=("Segoe UI", 9), anchor="w")
        self.text, self.words_at, self.state_text, self.state_at, self.shown, self.made = "", 0.0, "", 0.0, False, False

    def _through(self):
        """Clicks pass through, it never takes focus, and it has no taskbar button."""
        u32 = ctypes.windll.user32
        hwnd = u32.GetAncestor(self.win.winfo_id(), 2)
        u32.SetWindowLongW(hwnd, -20, u32.GetWindowLongW(hwnd, -20) | 0x80000 | 0x20 | 0x08000000 | 0x80)
        self.made = True

    def set_words(self, text):
        self.text, self.words_at = text.strip(), time.time()

    def tick(self, state, doing, ox, oy, osize):
        """Called every frame by the orb: the bar's text, place and fade."""
        now = time.time()
        status = status_text(state, doing)
        if status != self.state_text:
            if self.state_text and not status:
                self.state_at = now
            self.state_text = status
        elif status:
            self.state_at = now
        show_words, show_status, alpha = visible(now, self.words_at, bool(self.text), status, self.state_at)
        if alpha <= 0.0:
            if self.shown:
                self.win.withdraw()
                self.shown = False
            return
        shown_words = " ".join(self.text.split()[-18:]) if show_words else ""
        self.words.configure(text=shown_words)
        self.status.configure(text=self.state_text if show_status and self.state_text else ("" if not show_status else self.status.cget("text")))
        for w in (self.words, self.status):
            w.pack_forget()
        if shown_words:
            self.words.pack(anchor="w")
        if self.status.cget("text"):
            self.status.pack(anchor="w")
        self.win.update_idletasks()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        sw = self.win.winfo_screenwidth()
        x = max(4, min(ox + osize // 2 - w // 2, sw - w - 4))
        y = oy - h - 6
        if y < 4:
            y = oy + osize + 6
        self.win.geometry(f"+{x}+{y}")
        self.win.attributes("-alpha", 0.94 * alpha)
        if not self.shown:
            self.win.deiconify()
            self.shown = True
            if not self.made:
                self.win.update_idletasks()
                self._through()
