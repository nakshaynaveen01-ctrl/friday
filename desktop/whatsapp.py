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
        self.stage = ""  # where a call got to, for the log (no names)

    def _press(self, name):
        try:
            return self.h.click_named(name)
        except self.h.NeedsYes as q:
            if not self.confirm(str(q)):  # her real spoken yes, asked again with what's on the screen
                raise ValueError("You said no, so I didn't call.")
            return self.h.click_named(name, yes=True)

    def open_chat(self, name, said="call"):
        """Open WhatsApp and the chat with this name (exactly one match, or it stops and says so). Used by calls and by "open the chat with ..."."""
        h = self.h
        self.stage = "open"
        h.open_app("WhatsApp")
        h.adopt(True)
        h.settle()
        self.stage = "search"
        h.press_keys("ctrl+f")
        h.type_named(name, "Search")
        self.pause(0.3)
        h.settle()
        self.stage = "chat"
        try:
            h.click_named(name)  # exactly one chat with that name, or it stops and asks
        except h.Unsure:
            raise ValueError(f"I found more than one {name}, or none, so I didn't {said}.")
        h.settle()

    def dial(self, name):
        h = self.h
        self.open_chat(name)
        self.stage = "button"
        for button in CALL_BUTTONS:
            try:
                self._press(button)
                return
            except h.Unsure:
                continue
        raise ValueError("I couldn't find the call button.")

    # ---- incoming calls ----
    def incoming(self):
        """Who is calling, if WhatsApp is showing an incoming call (Accept and Decline buttons, in its own small window or inside the main one), else None. Reads the windows only."""
        for hwnd, _title, exe in self.h.windows():
            if not exe.startswith("whatsapp"):
                continue
            try:
                els = self.h._scan(hwnd)
            except Exception:  # noqa: BLE001
                continue
            buttons = [e["name"] for e in els if e["kind"] == "button"]
            if any(re.fullmatch(r"(accept|answer)( call| video call| voice call)?", n.strip(), re.I) for n in buttons):  # the Decline button is named differently from time to time: Accept alone is enough
                self.ring = hwnd
                words = [e["name"].strip() for e in els if e["kind"] in ("text", "dataitem") and 1 < len(e["name"].strip()) < 40
                         and not re.search(r"whatsapp|call|accept|decline|answer|incoming|ringing|video|voice", e["name"], re.I)]
                return words[0] if words else "someone"
        return None

    def labels(self):
        """The call-related button labels in WhatsApp's windows (no chat names), for the log when a ring was heard but no Accept button was found."""
        out = []
        for hwnd, _t, exe in self.h.windows():
            if exe.startswith("whatsapp"):
                try:
                    out += [e["name"][:30] for e in self.h._scan(hwnd) if e["kind"] == "button" and re.match(r"(accept|answer|decline|reject|ignore|end|mute|speaker|call|voice|video)", e["name"], re.I)]
                except Exception:  # noqa: BLE001
                    pass
        return sorted(set(out))[:12]

    def windows_seen(self):
        """What WhatsApp has open (program, size, whether it has a title): for the log when a ring was heard and no Accept button was found."""
        out = []
        for hwnd, title, exe in self.h.windows():
            if exe.startswith("whatsapp") or "whatsapp" in title.lower():
                l, t, r, b = self.h._rect(hwnd)
                out.append(f"{exe} {r - l}x{b - t}")
        return out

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
