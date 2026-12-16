"""Friday's floating orb: say "Hey Friday" to start talking and "stop" to end, or click it. Start it with pythonw bubble.py"""
import ctypes
import queue
import random
import socket
import sys
import threading
import time
import tkinter as tk

ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels, so clicks land where the screen says

import numpy as np  # noqa: E402

import hands  # noqa: E402
import quick  # noqa: E402
import voice_id  # noqa: E402
from agent import Agent  # noqa: E402
from blob import BANDS, COLORS, SIZE, Blob  # noqa: E402
from captions import Captions, Layer  # noqa: E402
from common import SETTINGS, log, save_settings  # noqa: E402
from voice import CANCEL, NO, STOP, YES, Ears, Mouth, learn  # noqa: E402

GREETINGS = ["Yes, Pookie?", "I'm up.", "Here, Pookie.", "Listening."]
FILLERS = ["One sec.", "Let me check.", "On it."]


class App:
    def __init__(self):
        self.state, self.ui, self.pending = "off", queue.Queue(), None
        self.root = tk.Tk()
        self.root.title("Friday bubble")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = SETTINGS["x"], SETTINGS["y"]
        if x is None or not (0 <= x <= sw - 40 and 0 <= y <= sh - 40):
            x, y = sw - SIZE - 8, sh - SIZE - 60
        self.root.geometry(f"{SIZE}x{SIZE}+{x}+{y}")
        self.blob, self.last = Blob(), time.time()
        self.layer = Layer(self.root, SIZE, SIZE)
        for event, do in (("<Button-1>", self._down), ("<B1-Motion>", self._drag), ("<ButtonRelease-1>", self._up), ("<Button-3>", self._menu)):
            self.root.bind(event, do)
        self.captions = Captions(self.root, self._button, self._typed)
        self.captions.place(x, y, SIZE, sh)
        self.tick_n, self.moved, self.hidden = 0, False, False
        self.mouth = Mouth(self._spoken, GREETINGS + FILLERS)
        self.agent, self.ears = Agent(self), Ears(self)
        self.mouth.hold = lambda: self.ears.talking
        self.ears.start()
        threading.Thread(target=hands.load_apps, daemon=True).start()
        self._tick()

    # ---- called from other threads ----
    def set_state(self, s):
        self.state = s

    def idle(self, s):
        if self.mouth.speaking:
            self.state = "speaking"
        elif not self.agent.busy and not self.pending:
            self.state = s

    def _spoken(self, words, began, first, last):
        """The mouth starts a sentence: its words float in as she says them."""
        self.ui.put(lambda: self.captions.say(words, began, 3.5 if last else 8, fresh=first))

    def note(self, text, secs=60):
        self.ui.put(lambda: self.captions.status(text, secs))

    def show(self, text, sub, secs):
        words = [(i * 0.06, w) for i, w in enumerate(text.split())]
        self.ui.put(lambda: (self.captions.say(words, time.time(), secs), self.captions.status(sub, secs)))

    def ready(self):
        self.show("Say “Hey Friday”", "and “stop” when you're done", 5)

    def greet(self):
        self.note("Listening", 12)
        self.mouth.say(random.choice(GREETINGS))

    def heard(self, text, woke=True):
        if STOP.match(text) or CANCEL.match(text):
            if self.pending:
                self.pending["done"].set()
            self.mouth.stop()
            self.agent.stop()
            self.ui.put(self.captions.clear)
            if STOP.match(text):
                self.ears.sleep()
                self.note("Okay, sleeping. Say “Hey Friday” to wake me.", 3)
        elif self.pending:
            if NO.match(text) or YES.match(text):
                self.pending["yes"] = not NO.match(text)
                self.pending["done"].set()
        elif self.agent.busy:
            self.agent.extra.append(text)
            self.note(f"“{text[:60]}”")
        else:
            self.mouth.stop()
            self.agent.busy = True
            self.state = "thinking"
            self.ui.put(self.captions.clear)  # also takes any old yes/no away
            self.note(f"“{text[:60]}”")
            threading.Thread(target=self._do, args=(text,), daemon=True).start()

    def _do(self, text):
        simple = quick.plan(text)
        if not simple:
            return self.agent.run(text)
        say, act = simple
        began = time.time()
        if say:
            self.mouth.say(say)
        try:
            hands.begin(text)
            if act:
                act()
        except Exception as e:
            self.mouth.say(str(e)[:150] if isinstance(e, (hands.Blocked, ValueError)) else "That didn't work, Pookie.")
        finally:
            hands.finish()
            self.agent.busy = False
            self.agent.remember(text, say or "Done.")
            self.note("", 2)
            log.info("quick command took %.1f s", time.time() - began)

    def step(self, label):
        self.state = "working"
        self.note(label)

    def answer(self, text):
        if self.agent.stop_flag:  # told to stop: be quiet about it
            return
        self.note("", 2)
        self.mouth.say(text)
        self.ears.barge.keep()

    def copy(self, text):
        self.ui.put(lambda: (self.root.clipboard_clear(), self.root.clipboard_append(text)))

    def filler(self):
        self.mouth.say(random.choice(FILLERS))

    def confirm(self, question):
        p = self.pending = {"done": threading.Event(), "yes": False}
        self.mouth.say(question)
        self.ui.put(lambda: setattr(self.captions, "ask", True))
        self.note("say yes or no", 30)
        self.state = "awake"
        p["done"].wait(30)
        self.pending = None
        self.ui.put(lambda: (self.captions.clear(), self.captions.status("Okay", 30)))
        log.info("confirmation: %s", "yes" if p["yes"] else "no")
        return p["yes"]

    def _button(self, yes):
        if self.pending:
            self.pending["yes"] = yes
            self.pending["done"].set()

    def _typed(self, text):
        if self.ears.listen_now or not text:
            self.ears.listen_now = False
        self.heard(text)

    # ---- blob ----
    def _place(self):
        self.captions.place(self.root.winfo_x(), self.root.winfo_y(), SIZE, self.root.winfo_screenheight())

    def _down(self, e):
        self.grab, self.moved = (e.x_root, e.y_root, self.root.winfo_x(), self.root.winfo_y()), False

    def _drag(self, e):
        gx, gy, x, y = self.grab
        if self.moved or abs(e.x_root - gx) + abs(e.y_root - gy) > 6:
            self.moved = True
            self.root.geometry(f"+{x + e.x_root - gx}+{y + e.y_root - gy}")
            self._place()

    def _up(self, _e):
        if self.moved:
            SETTINGS["x"], SETTINGS["y"] = self.root.winfo_x(), self.root.winfo_y()
            save_settings()
            self._place()
        elif self.agent.busy or self.mouth.speaking:  # a click while she's working or talking means stop
            self.heard("cancel")
        else:
            self.ears.listen_now = True
            self.captions.type_here()

    def _menu(self, e):
        m, on = tk.Menu(self.root, tearoff=0), SETTINGS["listening"]
        if self.ears.open:
            m.add_command(label="End conversation", command=lambda: self.heard("stop"))
        m.add_command(label="Turn microphone off" if on else "Turn microphone on", command=self._mic)
        m.add_command(label="Learn my voice again" if voice_id.active() else "Learn my voice (only obey me)",
                      command=lambda: threading.Thread(target=self._learn, daemon=True).start())
        if voice_id.active():
            m.add_command(label="Forget my voice", command=voice_id.forget)
        m.add_command(label="Forget what you learned", command=self.agent.memory.forget)
        m.add_command(label="Sign in to sites for background work", command=lambda: threading.Thread(target=self.agent.web.sign_in, daemon=True).start())
        m.add_separator()
        m.add_command(label="Close Friday", command=self.root.destroy)
        m.tk_popup(e.x_root, e.y_root)

    def _mic(self):
        on = SETTINGS["listening"] = not SETTINGS["listening"]
        save_settings()
        self.show("Microphone on" if on else "Microphone off", "say “Hey Friday”" if on else "click me when you want to talk", 3)

    def _learn(self):
        if not voice_id.ensure_model() or self.ears.model is None:
            return self.show("I'm not ready to learn your voice yet.", "try again in a minute", 6)
        ok = learn(self.ears, lambda i, line: self.show(f"“{line}”", f"read this out loud ({i + 1} of 3)", 30))
        self.show("Got it. I only listen to you now." if ok else "I didn't hear that clearly.", "" if ok else "right-click me and try again", 6)

    def _tick(self):
        while not self.ui.empty():
            self.ui.get()()
        s = "off" if self.ears.model is None and not self.agent.busy else self.state
        if self.mouth.busy:
            s, voice = "speaking", self.mouth.bands()  # she moves with her own voice too
        elif s not in ("idle", "off") and time.time() - self.ears.voice_at < 0.2:
            voice = self.ears.voice
        else:
            voice = np.zeros(BANDS, np.float32)
        now = time.time()
        if not self.hidden:
            self.layer.show(self.blob.step(min(now - self.last, 0.1), s, voice))
        self.last = now
        self.captions.draw(tuple(int(120 + c * 0.53) for c in COLORS[s]))
        self.tick_n += 1
        if self.tick_n % 12 == 0:
            hands.note_foreground()
            hide = hands.fullscreen() and s in ("idle", "off") and not self.captions.shown  # stay out of films and games
            if hide != self.hidden:
                self.hidden = hide
                if hide:
                    self.layer.blank()
        if self.tick_n % 60 == 0:
            self.root.attributes("-topmost", True)
        self.root.after(24 if s not in ("idle", "off") or self.blob.life > 0.02 or self.captions.shown else 200 if self.hidden else 36, self._tick)


if __name__ == "__main__":
    one = socket.socket()
    try:
        one.bind(("127.0.0.1", 43219))  # only one bubble at a time
    except OSError:
        sys.exit(0)
    try:
        app = App()
        app.root.mainloop()
        app.agent.web.close()
    except Exception:
        log.exception("bubble crashed")
        raise
