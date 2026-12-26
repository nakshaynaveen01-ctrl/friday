"""Pookie's phone as a remote for this laptop: the "Laptop" page of the online Friday (behind the passcode) sends words, yes/no, stop, lock and "show me the screen".

The laptop only ever calls out; nothing on it listens to the internet. Every rule stays the same: what goes out to somebody still needs a yes, and a yes from the phone
counts only for the very question that was on the phone's screen. Replies and pictures leave this PC only while the page is open (or a picture was asked for)."""
import base64
import ctypes
import io
import threading
import time

import httpx

from common import ENV, SETTINGS, log

QUIET = 180  # after a command from the phone she answers there, not out loud in the room


def on():
    return SETTINGS.get("phone_access", True)


def locked():
    """Is the lock screen up? (Then only background jobs can work.)"""
    u = ctypes.windll.user32
    u.OpenInputDesktop.restype = ctypes.c_void_p
    d = u.OpenInputDesktop(0, False, 0x0100)
    if not d:
        return True
    u.CloseDesktop.argtypes = [ctypes.c_void_p]
    u.CloseDesktop(d)
    return False


def picture(wide=1400):
    from PIL import ImageGrab
    import hands
    im = hands.blacked(ImageGrab.grab().convert("RGB"))
    if im.width > wide:
        im = im.resize((wide, im.height * wide // im.width))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=62)
    return base64.b64encode(out.getvalue()).decode()


def job_qid(job):
    return f"j{job.id}-{abs(hash(job.question)) % 10**8}"


class Remote:
    def __init__(self, app, cloud, screen=picture, is_locked=locked):
        self.app, self.cloud, self.screen, self.is_locked = app, cloud, screen, is_locked
        self.feed, self.watching, self.last, self.shot, self.inside = [], False, 0.0, None, False
        self.lock, self.n = threading.Lock(), 0

    # ---- her answers ----
    def quiet(self):
        return time.time() - self.last < QUIET

    def local(self):
        """Somebody spoke to her here: she answers out loud again."""
        if not self.inside:
            self.last = 0.0

    def add(self, text, who="friday"):
        if (self.watching or self.quiet()) and str(text).strip():
            with self.lock:
                self.n = max(self.n + 1, int(time.time() * 1000))
                self.feed = (self.feed + [{"n": self.n, "who": who, "text": str(text)[:1500]}])[-30:]

    def wrap(self, say, show, skip=()):
        """Her mouth: from the phone, the words go to the phone and only float by on the screen."""
        def spoken(text):
            if text not in skip:
                self.add(text)
            if self.quiet():
                return show(text)
            return say(text)
        return spoken

    # ---- what the page shows ----
    def question(self):
        p = self.app.pending
        if p and p.get("q"):
            return {"id": p["id"], "text": p["q"][:900], "options": p.get("options") or []}
        job = next((j for j in self.app.jobs.running() if j.question), None)
        return {"id": job_qid(job), "text": f"{job.name[:60]}: {job.question}"[:900], "options": []} if job else None

    def state(self):
        return {"locked": self.is_locked(), "busy": bool(self.app.agent.busy), "question": self.question(),
                "next": self.app.sched.next() if getattr(self.app, "sched", None) else "",
                "jobs": [{"name": j.name[:60], "percent": 0 if j.state == "waiting" else j.percent()} for j in self.app.jobs.running()]}

    # ---- what the phone sent ----
    def handle(self, cmd):
        import voice
        kind, text = cmd.get("kind"), " ".join(str(cmd.get("text") or "").split())[:600]
        if not on():
            return
        self.last = time.time()
        log.info("from the phone: %s", kind)
        if kind == "stop":
            self._heard("stop")
            self.add("Stopped.")
        elif kind == "lock":
            ctypes.windll.user32.LockWorkStation()
            self.add("Locked. Only you can unlock it, at the laptop.")
        elif kind == "screen":
            try:
                self.shot = self.screen()
            except Exception as e:  # noqa: BLE001
                log.info("no picture of the screen: %s", type(e).__name__)
                self.add("I can't take a picture right now. The laptop may be locked.")
        elif kind == "answer":
            self.answer(cmd.get("id"), bool(cmd.get("yes")))
        elif kind == "text" and text:
            asked = self.question()
            if voice.yesno(text) is not None and len(text.split()) <= 6 and not voice.CANCEL.match(text):  # a typed "yes" is an answer: only for the question that was on the phone
                if asked and asked["id"] == cmd.get("id"):
                    return self.answer(asked["id"], voice.yesno(text)) if not asked["options"] else self._heard(text)
                return self.add("I'm not asking anything right now, so I did nothing with that.")
            if self.app.in_call:
                return self.add("I'm on a call. Try again when it's over.")
            self.app.note("From your phone: " + text[:60], 8)
            self._heard(text)

    def _heard(self, text):
        self.inside = True
        try:
            self.app.heard(text)
        finally:
            self.inside = False

    def answer(self, qid, yes):
        p = self.app.pending
        if p and p.get("q") and p["id"] == qid:
            p["yes"] = yes
            p["done"].set()
            return
        job = next((j for j in self.app.jobs.running() if j.question and job_qid(j) == qid), None)
        if job:
            return self.app.jobs.answer(job, yes)
        self.add("That question is over, so I did nothing with your answer.")

    # ---- the line to the online copy ----
    def listen(self):
        """Waits for the phone (the online copy holds the line for up to 20 s, so a command arrives at once)."""
        down = False
        while True:
            if not on():
                self.watching = False
                time.sleep(5)
                continue
            try:
                got = self.cloud("/api/remote/link", {}, 35)
            except (httpx.HTTPError, ValueError):
                got = None
            if got is None:  # offline, or the online copy is older than this
                if not down:
                    log.info("phone page: no line to the online copy")
                down, self.watching = True, False
                time.sleep(20)
                continue
            if down:
                log.info("phone page: the line is back")
            down, self.watching = False, bool(got.get("watching"))
            for cmd in got.get("commands", [])[:10]:
                try:
                    self.handle(cmd)
                except Exception:  # noqa: BLE001
                    log.exception("phone command failed")
                    self.add("That didn't work, Pookie.")

    def push(self):
        """While the page is open: what she is doing, what she said and what she asks, as it changes."""
        sent, at = None, 0.0
        while True:
            time.sleep(0.6)
            if not on() or not (self.watching or self.shot):
                sent = None
                continue
            try:
                state = self.state()
                with self.lock:
                    feed, shot = list(self.feed), self.shot
                if (state, feed) == sent and not shot and time.time() - at < 10:
                    continue
                if self.cloud("/api/remote/push", {"state": state, "feed": feed, **({"shot": shot} if shot else {})}, 20) is not None:
                    sent, at = (state, feed), time.time()
                    self.shot = None if self.shot is shot else self.shot
                else:
                    time.sleep(5)
            except (httpx.HTTPError, ValueError):
                time.sleep(3)
            except Exception:  # noqa: BLE001
                log.exception("phone page update failed")
                time.sleep(5)

    def start(self):
        if (ENV.get("FRIDAY_URL") or "").startswith("https://") and ENV.get("FRIDAY_PASSCODE"):
            for f in (self.listen, self.push):
                threading.Thread(target=f, daemon=True).start()
