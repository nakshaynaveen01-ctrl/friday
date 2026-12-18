"""Starts and ends a WhatsApp desktop call through the screen, the same careful way Friday clicks everything else.
The Voice call button is a "call" button, so hands asks for a yes; that yes is Pookie's spoken one (confirm), never one made up here."""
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

    def hangup(self):
        for button in END_BUTTONS:
            try:
                self.h.click_named(button)
                return
            except Exception:  # noqa: BLE001
                continue
