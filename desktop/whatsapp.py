"""Starts and ends a WhatsApp desktop call through the screen, the same careful way Friday clicks everything else.
The Voice call button is a "call" button, so hands asks for a yes; that yes is Pookie's spoken one (confirm), never one made up here."""
import re
import time

import hands

CALL_BUTTONS = ("Voice call", "Audio call", "Call")
END_BUTTONS = ("End call", "Leave call", "End", "Hang up")


def _plain(text):
    return " ".join(re.sub(r"[^\w]+", " ", str(text).lower()).split())


def _is_compose(e):
    return e["name"].lower().startswith("type a message")


STAMP = re.compile(r"\s+(?:\d{1,2}:\d{2}\s?(?:am|pm)|\d{1,2}/\d{1,2}/\d{2,4}|yesterday|today|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b.*$", re.I)
HEADERS = {"chats", "contacts", "messages", "groups in common", "groups", "links", "photos", "media", "documents", "channels", "communities"}


def _chat_choice(name):
    """A function that, given the scanned window, returns the index of the one chat (or contact) row for this name, or None when there is none or more than one.
    Rows are named "<name> <time or date> <last message>"; only the Chats and Contacts sections count (a name inside a message does not)."""
    want = _plain(name)

    def choose(found):
        section, rows = None, {}
        for i, e in enumerate(found):
            if e["kind"] != "dataitem":
                continue
            n = _plain(e["name"])
            if n in HEADERS:
                section = n
            elif section in ("chats", "contacts"):
                rows.setdefault(section, []).append((i, _plain(STAMP.sub("", e["name"]))))
        for sec in ("chats", "contacts"):
            r = rows.get(sec, [])
            pool = [x for x in r if x[1] == want] or [x for x in r if x[1].startswith(want + " ")] or [x for x in r if want in x[1]]
            names = {x[1] for x in pool}  # the same row is listed twice (outer and inner): that is one chat
            if len(names) == 1:
                return pool[0][0]
            if len(names) > 1:
                return None
        return None
    return choose


def choose_ready(h, choose):
    """Are the search rows there yet (does choose find the one row)?"""
    try:
        for hwnd, _t, exe in h.windows():
            if exe.startswith("whatsapp"):
                return choose(h._scan(hwnd)) is not None
    except Exception:  # noqa: BLE001
        return False
    return False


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
        """Open WhatsApp and the chat with this name (exactly one match, or it stops and says so). Used by calls, by sending and by "open the chat with ...".
        Found on a real WhatsApp: Ctrl+F is "find in this chat", the search box loses its name once it has text, and a result row is named
        "<name> <time> <last message>", so the box is the window's one non-message box and the row is chosen by the start of its name."""
        h = self.h
        self.stage = "open"
        h.open_app("WhatsApp")
        h.adopt(True)
        for _ in range(12):  # the task must really be in WhatsApp's window before anything is typed
            if h.switch_to("WhatsApp", "whatsapp"):
                break
            self.pause(0.5)
        else:
            raise ValueError("I couldn't bring WhatsApp to the front, so I didn't " + said + ".")
        h.settle()
        self.stage = "filter"
        for how in ("auto", "mouse"):  # a chat-list filter such as "Unread" hides every other chat from the search
            try:
                h.press_where(lambda f: next((i for i, e in enumerate(f) if e["kind"] == "button" and e["name"] == "All"), None), how=how)
                self.pause(0.4)
            except (h.Unsure, ValueError):
                break
        self.stage = "search"
        for attempt in range(3):  # the list can still be moving right after the filter press
            try:
                h.type_in_edit(name, lambda e: not _is_compose(e))
                break
            except h.Unsure:
                raise ValueError("I couldn't find WhatsApp's search box.")
            except ValueError:
                if attempt == 2:
                    raise
                self.pause(0.8)
                h.settle()
        self.stage = "results"
        choose, end = _chat_choice(name), time.time() + 4
        while True:  # the rows arrive a moment after the typing
            self.pause(0.3)
            h.settle()
            if choose_ready(h, choose):
                break
            if time.time() > end:
                raise ValueError(f"I found more than one {name}, or none, so I didn't {said}.")
        self.stage = "chat"
        for how in ("auto", "post", "mouse"):  # the quiet press is ignored by WhatsApp's chat rows, so check each time that the chat really opened
            try:
                h.press_where(choose, how=how)
            except h.Unsure:
                break
            except ValueError:  # that way couldn't reach the row (covered / moved): try the next
                self.pause(0.4)
                h.settle()
                continue
            self.pause(0.7)
            h.settle()
            if self.opened(name):
                return
        raise ValueError(f"I couldn't open the chat with {name}, so I didn't {said}.")

    def opened(self, name):
        """Is the chat with this name the one open now? WhatsApp's message box is called "Type a message to <chat name>"."""
        box = self._compose()
        if box is None:
            return False
        shown = _plain(re.sub(r"^type a message( to)?", "", box["name"], flags=re.I))
        want = _plain(name)
        if want in ("you", "me", "myself"):
            return "you" in shown.split() or shown == ""  # your own chat
        return bool(shown) and all(w in shown.split() for w in want.split())

    def send(self, name, message):
        """Open the chat, type the message and send it, then check it is really in the chat. The caller already has Pookie's spoken yes. Returns what really happened."""
        h = self.h
        self.open_chat(name, "send it")
        if not self.opened(name):  # never type into whatever chat happens to be open
            raise ValueError(f"The chat with {name} isn't the one open, so I didn't send anything.")
        self.stage = "type"
        box = self._compose()
        if box is None:
            raise ValueError("I couldn't find the message box, so I didn't send it.")
        if str(box.get("value") or "").strip():
            raise ValueError("There is already a draft in that chat, so I left it alone and didn't send anything.")
        h.type_in_edit(message, _is_compose, clear=True)
        self.pause(0.4)
        self.stage = "send"
        try:
            h.click_named("Send", yes=True)
        except (h.Unsure, ValueError):
            h.press_keys("enter", yes=True)
        h.settle()
        self.pause(0.8)
        return f"Sent to {name}." if self.in_chat(message) else f"I pressed send to {name}, but I can't see the message in the chat yet. Please check."

    def _compose(self):
        for hwnd, _t, exe in self.h.windows():
            if exe.startswith("whatsapp"):
                try:
                    return next((e for e in self.h._scan(hwnd) if e["kind"] == "edit" and _is_compose(e)), None)
                except Exception:  # noqa: BLE001
                    return None
        return None

    def in_chat(self, message):
        """Is this message now shown in WhatsApp's window? (its first few words, anywhere in the chat)"""
        words = re.sub(r"[^\w ]+", " ", message.lower()).split()[:6]
        needle = " ".join(words)
        for hwnd, _t, exe in self.h.windows():
            if exe.startswith("whatsapp"):
                try:
                    for e in self.h._scan(hwnd):
                        if e["kind"] != "edit" and needle and needle in " ".join(re.sub(r"[^\w ]+", " ", e["name"].lower()).split()):
                            return True
                except Exception:  # noqa: BLE001
                    pass
        return False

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
