"""Starts and ends a WhatsApp desktop call through the screen, the same careful way Friday clicks everything else.
The Voice call button is a "call" button, so hands asks for a yes; that yes is Pookie's spoken one (confirm), never one made up here."""
import re
import time

import hands

CALL_BUTTONS = ("Voice call", "Audio call", "Call")
END_BUTTONS = ("End call", "Leave call", "End", "Hang up")


class WhatsApp:
    def __init__(self, confirm, h=hands, pause=time.sleep):
        self.confirm, self.h, self.pause = confirm, h, pause

    def _press(self, name):
        try:
            return self.h.click_named(name)
        except self.h.NeedsYes as q:
            if not self.confirm(str(q)):  # her real spoken yes, asked again with what's on the screen
                raise ValueError("You said no, so I didn't call.")
            return self.h.click_named(name, yes=True)

    def dial(self, name):
        h = self.h
        h.open_app("WhatsApp")
        h.adopt(True)
        h.settle()
        h.press_keys("ctrl+f")
        h.type_named(name, "Search")
        self.pause(1.0)
        h.settle()
        try:
            h.click_named(name)  # exactly one chat with that name, or it stops and asks
        except h.Unsure:
            raise ValueError(f"I found more than one {name}, or none, so I didn't call.")
        h.settle()
        for button in CALL_BUTTONS:
            try:
                self._press(button)
                return
            except h.Unsure:
                continue
        raise ValueError("I couldn't find the call button.")

    # ---- incoming calls ----
    def incoming(self):
        """Who is calling, if WhatsApp is showing an incoming call (a small window with Accept and Decline), else None. Reads the window only."""
        for hwnd, _title, exe in self.h.windows():
            if not exe.startswith("whatsapp"):
                continue
            l, t, r, b = self.h._rect(hwnd)
            if r - l > 700 or b - t > 600:  # the main window is big; the ring is a small one
                continue
            try:
                els = self.h._scan(hwnd)
            except Exception:  # noqa: BLE001
                continue
            buttons = [e["name"] for e in els if e["kind"] == "button"]
            if any(re.fullmatch(r"(accept|answer)( call)?", n.strip(), re.I) for n in buttons) and any(re.fullmatch(r"(decline|reject)( call)?", n.strip(), re.I) for n in buttons):
                self.ring = hwnd
                words = [e["name"].strip() for e in els if e["kind"] in ("text", "dataitem") and 1 < len(e["name"].strip()) < 40
                         and not re.search(r"whatsapp|call|accept|decline|answer|incoming|ringing|video|voice", e["name"], re.I)]
                return words[0] if words else "someone"
        return None

    def accept(self):
        self._invoke(r"(accept|answer)( call)?")

    def decline(self):
        self._invoke(r"(decline|reject)( call)?")

    def _invoke(self, pattern):
        hwnd = getattr(self, "ring", 0)
        if not hwnd:
            raise ValueError("no call is ringing")
        for e in self.h._scan(hwnd):
            if e["kind"] == "button" and re.fullmatch(pattern, e["name"].strip(), re.I):
                self._press_element(hwnd, e)
                return
        raise ValueError("the answer button is gone")

    def _press_element(self, hwnd, e):
        import uiautomation as auto
        ctrl = auto.ControlFromHandle(hwnd)
        for name in (e["name"],):
            btn = ctrl.ButtonControl(searchDepth=12, Name=name)
            if btn.Exists(1, 0.2):
                btn.Invoke()
                return
        raise ValueError("couldn't press the button")

    def hangup(self):
        for button in END_BUTTONS:
            try:
                self.h.click_named(button)
                return
            except Exception:  # noqa: BLE001
                continue
