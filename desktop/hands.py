"""Friday's eyes and hands on this PC: reads the active window, clicks, types and opens things.

The safety rules live here, in code, so a web page or email that tries to give Friday orders can't talk past them:
  Blocked     - she refuses; the user does it by hand (passwords, payments, deleting, terminals, Claude).
  NeedsYes    - she asks, but only when something would go out, be installed or agreed to that the user did NOT ask for.
                Everything else (clicks, links, Enter, websites) she just does.
"""
import base64
import contextlib
import ctypes
import threading
import difflib
import io
import json
import os
import re
import subprocess
import sys
import time
import webbrowser
from ctypes import wintypes
from urllib.parse import quote_plus, urlparse

sys.coinit_flags = 0  # before comtypes loads: screen objects are shared between Friday's threads, so every thread joins the one shared COM room
try:
    import comtypes  # noqa: E402
except OSError:  # something loaded earlier (the sound library) already chose for this thread
    sys.coinit_flags = 2
    import comtypes  # noqa: E402
import uiautomation as auto  # noqa: E402
import privacy  # noqa: E402
import uicache  # noqa: E402
from common import log  # noqa: E402
from PIL import Image

u32 = ctypes.windll.user32
u32.GetForegroundWindow.restype = wintypes.HWND


class Blocked(Exception):
    pass


class NeedsYes(Exception):
    pass


class Busy(Exception):
    """The user is using the mouse themselves."""


BLOCK_APPS = {"claude.exe", "protonpass.exe", "windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "regedit.exe",
              "mmc.exe", "keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "sechealthui.exe",
              "searchhost.exe", "startmenuexperiencehost.exe", "consent.exe", "credentialuibroker.exe"}
PRIVATE = re.compile(r"proton ?pass|net ?banking|\bbank\b|password|passkey|wallet|1password|bitwarden|\bkeys?\b.*(api|secret)|api keys?|\.env\b|\bclaude\b", re.I)
NEVER = re.compile(r"\b(pay|pay now|buy|buy now|purchase|place (your )?order|checkout|transfer|withdraw|deposit|trade|sell|delete|erase|format|empty (recycle )?(bin|trash))\b", re.I)
ALWAYS = r"(?!)"  # matches nothing: sending and posting get one yes every time, as Pookie's rules say
# Button word -> the user's own words that mean they want it. If they said one of them, she doesn't ask.
ASKS = [(re.compile(rf"\b({button})\b", re.I), re.compile(rf"\b({said})", re.I)) for button, said in (
    (r"send|send (now|message|email)", ALWAYS),
    (r"post|publish|tweet|repost|retweet", ALWAYS),
    (r"submit", r"submit|apply|fill|sign ?up|register|send|finish|complete"),
    (r"install|uninstall", r"install|uninstall|download|get|remove|set ?up"),
    (r"agree|authori[sz]e|grant( access)?|allow access", r"agree|accept|allow|authori|grant|connect|permission"),
    (r"sign out|log ?out|reset|deactivate", r"sign ?out|log ?out|reset|deactivate"),
    (r"(video |voice )?call|block|report", r"call|ring|phone|block|report"))]
TOLD = re.compile(r"^\W*(yes|yeah|yep|sure|go ahead|do it|do that|continue|carry on|go on)\b", re.I)
OUTBOX = re.compile(r"whatsapp|telegram|messenger|discord|slack|teams|gmail|outlook|\bmail\b|inbox|instagram|linkedin|messages", re.I)
SECRET_FIELD = re.compile(r"pass(word|code)|\bpin\b|\botp\b|cvv|card number|security code|verification code|aadhaar|\bpan\b|account number|api key|secret|token", re.I)
CODE = re.compile(r"(\b(?:otp|code|pin|passcode|verification)\b\D{0,25})\d[\d -]{2,9}\d|\b\d{4,8}(?=\s+is your\b)", re.I)
ADDRESS_BAR = re.compile(r"address and search bar|address bar|search or enter (web )?address", re.I)
SEARCH_BOX = re.compile(r"search|find|look up|query|filter|where to", re.I)
KNOWN_HOSTS = ("google.com", "google.co.in", "youtube.com", "gmail.com", "wikipedia.org", "github.com", "instagram.com", "linkedin.com",
               "reddit.com", "x.com", "whatsapp.com", "amazon.in", "flipkart.com", "alibaba.com", "spotify.com", "canva.com", "netflix.com")

KINDS = {50000: "button", 50002: "checkbox", 50003: "combo", 50004: "edit", 50005: "link", 50007: "item", 50011: "menuitem",
         50013: "radio", 50019: "tab", 50020: "text", 50024: "treeitem", 50029: "dataitem", 50030: "document", 50031: "splitbutton"}
VK = {"enter": 13, "tab": 9, "esc": 27, "escape": 27, "space": 32, "backspace": 8, "delete": 46, "home": 36, "end": 35, "pageup": 33,
      "pagedown": 34, "left": 37, "up": 38, "right": 39, "down": 40, "ctrl": 17, "shift": 16, "alt": 18, "win": 91, "f5": 116, "f11": 122, "plus": 187, "minus": 189,
      "volumeup": 175, "volumedown": 174, "volumemute": 173, "playpause": 179, "nexttrack": 176, "prevtrack": 177}
MEDIA = {"volumeup", "volumedown", "volumemute", "playpause", "nexttrack", "prevtrack"}
OK_WIN = {"win+d", "win+left", "win+right", "win+up", "win+down", "win+tab"}

_room = threading.local()


def _com():
    """Join this thread to the shared COM room, once, and never leave: elements it found stay valid after it ends."""
    if not getattr(_room, "joined", False):
        try:
            comtypes.CoInitializeEx(0)
        except OSError:
            pass  # already set up another way
        _room.joined = True
    return contextlib.nullcontext()


_pid = os.getpid()
_elements = []
_last_hwnd = 0   # the window the user was last in
_task = None     # while a task runs: {"hwnd", "title", "said", "mouse"}; Friday only touches this window
_apps = None


# ---- windows ----
def _proc(hwnd):
    pid = wintypes.DWORD()
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)
    if not h:
        return pid.value, ""
    buf, n = ctypes.create_unicode_buffer(520), wintypes.DWORD(520)
    ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
    ctypes.windll.kernel32.CloseHandle(h)
    return pid.value, os.path.basename(buf.value).lower()


def _title(hwnd):
    buf = ctypes.create_unicode_buffer(300)
    u32.GetWindowTextW(hwnd, buf, 300)
    return buf.value


def windows():
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        cloaked = wintypes.DWORD()
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(h), 14, ctypes.byref(cloaked), 4)
        if u32.IsWindowVisible(h) and not cloaked.value and _title(h) and not (u32.GetWindowLongW(h, -20) & 0x80):
            pid, exe = _proc(h)
            if pid != _pid and _title(h) != "Program Manager":
                out.append((h, _title(h), exe))
        return True

    u32.EnumWindows(each, 0)
    return out


def away():
    """Seconds since the mouse or keyboard was last touched."""
    class Last(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]
    last = Last(8, 0)
    u32.GetLastInputInfo(ctypes.byref(last))
    return ((ctypes.windll.kernel32.GetTickCount() - last.tick) & 0xFFFFFFFF) / 1000


def note_foreground():
    """Remember the window the user was in, so Friday's own bubble never counts as 'the active window'."""
    global _last_hwnd
    h = u32.GetForegroundWindow()
    if h and _proc(h)[0] != _pid and _title(h):
        _last_hwnd = h


def begin(said):
    """Lock a task to the window it starts in. Only Friday's own steps can move it to another one."""
    global _task
    _task = None
    h = target()
    _task = {"hwnd": h, "title": _plain(h), "said": said, "mouse": None}


def no_effect():
    """The last quiet press changed nothing."""
    if _task and _task.get("pressed"):
        _task.setdefault("dead", set()).add(_task["pressed"])


def finish():
    global _task
    _task = None


def _plain(hwnd):
    return re.sub(r"[\d().,]+", "", _title(hwnd)).strip() if hwnd else ""


def adopt(jump=False):
    """After one of Friday's own steps. The task stays in its window while the user works elsewhere; it moves only when she opened
    something (jump), or when its own app put up a new window."""
    if _task:
        h = u32.GetForegroundWindow()
        if h and _proc(h)[0] != _pid and _title(h) and (jump or _proc(h)[0] == _proc(_task["hwnd"])[0]):
            _task["hwnd"] = h
        _task["title"], _task["mouse"] = _plain(_task["hwnd"]), _mouse()


def switch_to(title, exe_part=""):
    """The task moves to the open window with this exact title (and app), brought to the front. False if there is none."""
    for hwnd, t, exe in windows():
        if t == title and exe_part.lower() in str(exe).lower():
            _focus(hwnd)
            u32.BringWindowToTop(wintypes.HWND(hwnd))  # forward even when another app's window sits on top of it
            u32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(0), 0, 0, 0, 0, 0x0043)
            time.sleep(0.3)
            if _task:
                _task["hwnd"] = hwnd
                _task["title"], _task["mouse"] = _plain(hwnd), _mouse()
            return True
    return False


def fullscreen():
    """A video or game fills the screen."""
    h = u32.GetForegroundWindow()
    if not h or _title(h) in ("", "Program Manager") or _proc(h)[0] == _pid:
        return False
    l, t, r, b = _rect(h)
    return l <= 0 and t <= 0 and r >= u32.GetSystemMetrics(0) and b >= u32.GetSystemMetrics(1) and not u32.IsZoomed(h) \
        or (u32.GetWindowLongW(h, -16) & 0xC00000) == 0 and r - l >= u32.GetSystemMetrics(0) and b - t >= u32.GetSystemMetrics(1)


def _mouse():
    pt = wintypes.POINT()
    u32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def _hands_off(mouse=True):
    """Before touching anything: is the user using the mouse, or did they change the page?"""
    if not _task:
        return
    a = _task["mouse"]
    for _ in range(20):  # the user is moving the mouse: wait until it rests for half a second
        b = _mouse()
        if not mouse or a is None or abs(a[0] - b[0]) + abs(a[1] - b[1]) < 12:
            break
        a = b
        time.sleep(0.5)
    else:
        raise Busy
    _task["mouse"] = a and _mouse()
    if not u32.IsWindow(_task["hwnd"]):
        raise ValueError("The window I was working in was closed.")
    if _plain(_task["hwnd"]) != _task["title"]:
        _task["title"] = _plain(_task["hwnd"])
        _elements.clear()
        raise ValueError("The page in this window changed. Call see again. If it's not the page for this task any more, stop and ask.")


def target():
    if _task and u32.IsWindow(_task["hwnd"]):
        return _task["hwnd"]
    note_foreground()
    if _last_hwnd and u32.IsWindow(_last_hwnd):
        return _last_hwnd
    w = windows()
    return w[0][0] if w else 0


def _focus(hwnd):
    global _last_hwnd
    if u32.IsIconic(hwnd):
        u32.ShowWindow(hwnd, 9)
    if u32.GetForegroundWindow() != hwnd:
        u32.keybd_event(0x12, 0, 0, 0)  # an Alt tap lets a background app bring a window forward
        u32.SetForegroundWindow(hwnd)
        u32.keybd_event(0x12, 0, 2, 0)
        for _ in range(25):
            if u32.GetForegroundWindow() == hwnd:
                break
            time.sleep(0.01)
    _last_hwnd = hwnd
    return u32.GetForegroundWindow() == hwnd


def active_title():
    h = target()
    if h and (PRIVATE.search(_title(h)) or privacy.match(_title(h), _proc(h)[1])):
        return "a private window"  # its title can say what is in it
    return f"{_title(h)} ({_proc(h)[1]})" if h else "none"


def _hidden(hwnd):
    """Pookie said never to look at this app: nothing in it is read, whoever asks."""
    if app := privacy.match(_title(hwnd), _proc(hwnd)[1]):
        raise Blocked(f"Pookie told me to stay out of {app}.")


def blacked(img):
    """A picture of the whole screen with every private window painted black (where it is really visible)."""
    out = img.copy()
    for hwnd, title, exe in reversed(windows()):  # from the back to the front
        if u32.IsIconic(hwnd):
            continue
        l, t, r, b = _rect(hwnd)
        box = max(l, 0), max(t, 0), min(r, img.width), min(b, img.height)
        if box[2] > box[0] and box[3] > box[1]:
            secret = exe in ("protonpass.exe", "keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe") or PRIVATE.search(title) and not re.search(r"\bclaude\b", title, re.I) or privacy.match(title, exe)
            out.paste((0, 0, 0) if secret else img.crop(box), box)
    return out


def _guard(hwnd):
    exe, title = _proc(hwnd)[1], _title(hwnd)
    if not exe:
        raise Blocked("That window runs with admin rights, so I can't touch it.")
    if exe in BLOCK_APPS or PRIVATE.search(title):
        raise Blocked(f"I stay out of {title or exe}. That one is for you to do by hand.")
    _hidden(hwnd)


# ---- seeing ----
def see(text_limit=2500):
    """Everything readable and clickable in the active window, numbered."""
    global _elements
    hwnd = target()
    if not hwnd:
        return "No window is open."
    _guard(hwnd)
    with _com():
        end = time.time() + 0.7  # browsers switch accessibility on at the first request: look again until it is there
        while True:
            found = _scan(hwnd)
            if len([e for e in found if e["kind"] != "text"]) >= 6 or time.time() > end:
                break
            time.sleep(0.05)
    _elements = [e for e in found if e["kind"] not in ("text", "document")][:110]
    lines = [f'{i} {e["kind"]} "{e["name"][:70]}"' + (f' = "{e["value"][:60]}"' if e["value"] else "") + (" (focused)" if e["focus"] else "")
             for i, e in enumerate(_elements)]
    seen, text = set(), []
    for e in found:
        if e["kind"] == "text" and e["name"] not in seen:
            seen.add(e["name"])
            text.append(e["name"])
    out = f"WINDOW: {_title(hwnd)}\nELEMENTS:\n" + "\n".join(lines) + "\nTEXT ON SCREEN:\n" + " | ".join(text)[:text_limit]
    return CODE.sub(lambda m: (m.group(1) or "") + "[code hidden]", out)


def settle(most=1.2):
    """Wait for the window to change and stop changing, not for a fixed time: done as soon as it changed and is still, or after 0.2 s if nothing changed."""
    hwnd, start = target(), time.time()
    if hwnd and _proc(hwnd)[1] in _heavy:  # one count of WhatsApp's window takes 2.5 s: a short fixed wait is far quicker
        time.sleep(min(0.3, most))
        return
    first = last = None
    with _com():
        while hwnd and time.time() - start < most:
            began = time.time()
            now = (_title(hwnd), _count(hwnd))
            if time.time() - began > 0.25:  # a huge window: counting it again would cost more than the wait
                return
            first = now if first is None else first
            if now == last and (now != first or time.time() - start > 0.2):
                return
            last = now
            time.sleep(0.03)


def _count(hwnd):
    iua = auto.uiautomation._AutomationClient.instance().IUIAutomation
    try:
        found = iua.ElementFromHandle(hwnd).FindAll(4, iua.CreatePropertyCondition(30022, False))
        return found.Length
    except Exception:
        return 0


_heavy = {"whatsapp.root.exe", "spotify.exe"}  # apps that list thousands of things scrolled out of sight
_LEAF = {50000, 50002, 50004, 50006, 50013, 50020}


def _visible(hwnd, iua, cache, secs=1.2):
    """Walk down only through what is really inside the window, skipping everything scrolled away."""
    left, top, right, bottom = _rect(hwnd)
    everything, todo, end = iua.CreateTrueCondition(), [iua.ElementFromHandle(hwnd)], time.time() + secs
    while todo and time.time() < end:
        e = todo.pop()
        kids, down = e.FindAllBuildCache(2, everything, cache), []
        for i in range(kids.Length):
            k = kids.GetElement(i)
            r, kind = k.CachedBoundingRectangle, k.CachedControlType
            empty = r.right <= r.left or r.bottom <= r.top
            if not empty and (r.right <= left or r.left >= right or r.bottom <= top or r.top >= bottom):
                continue
            if kind in KINDS and not empty:
                yield k
            if kind not in _LEAF:
                down.append(k)
        todo += reversed(down)


def _scan(hwnd):
    _hidden(hwnd)
    found = _scan_raw(hwnd)
    try:
        uicache.remember(_proc(hwnd)[1], found, _plainly)
    except Exception:  # noqa: BLE001  (the cache is only a help)
        pass
    return found


def _cache_request(iua):
    cache = iua.CreateCacheRequest()
    for p in (30005, 30003, 30001, 30019, 30045, 30008, 30086, 30079):
        cache.AddProperty(p)
    return cache


def _find_direct(hwnd, names):
    """Ask Windows for just these exact names (visible ones): about a tenth of a second instead of reading the whole window."""
    iua = auto.uiautomation._AutomationClient.instance().IUIAutomation
    cond = None
    for n in names:
        c = iua.CreatePropertyCondition(30005, n)
        cond = c if cond is None else iua.CreateOrCondition(cond, c)
    if cond is None:
        return []
    arr = iua.ElementFromHandle(hwnd).FindAllBuildCache(4, iua.CreateAndCondition(iua.CreatePropertyCondition(30022, False), cond), _cache_request(iua))
    return _read((arr.GetElement(i) for i in range(min(arr.Length, 40))), hwnd)


def _scan_raw(hwnd):
    iua = auto.uiautomation._AutomationClient.instance().IUIAutomation
    cache = iua.CreateCacheRequest()
    for p in (30005, 30003, 30001, 30019, 30045, 30008, 30086, 30079):
        cache.AddProperty(p)
    exe, began = _proc(hwnd)[1], time.time()
    if exe in _heavy and not u32.IsIconic(hwnd):
        return _read(_visible(hwnd, iua, cache), hwnd)
    kinds = iua.CreatePropertyCondition(30003, 50000)
    for k in KINDS:
        kinds = iua.CreateOrCondition(kinds, iua.CreatePropertyCondition(30003, k))
    cond = iua.CreateAndCondition(iua.CreatePropertyCondition(30022, False), kinds)
    arr = iua.ElementFromHandle(hwnd).FindAllBuildCache(4, cond, cache)
    out = _read((arr.GetElement(i) for i in range(min(arr.Length, 900))), hwnd)
    if time.time() - began > 0.7:
        _heavy.add(exe)
    return out


def _read(elements, hwnd):
    out = []
    for e in elements:
        try:
            r, kind = e.CachedBoundingRectangle, KINDS.get(e.CachedControlType, "item")
            secret = bool(e.CachedIsPassword)
            name = (e.CachedName or "").strip().replace("\n", " ")
            value = "" if secret or SECRET_FIELD.search(name) else str(e.GetCachedPropertyValue(30045) or "") if kind in ("edit", "combo") else ""
            if r.right - r.left < 3 or r.bottom - r.top < 3 or not (name or kind == "edit"):
                continue
            out.append({"name": name, "kind": kind, "x": (r.left + r.right) // 2, "y": (r.top + r.bottom) // 2,
                        "secret": secret, "value": value, "on": str(e.GetCachedPropertyValue(30086)) + str(e.GetCachedPropertyValue(30079)), "el": e, "focus": bool(e.CachedHasKeyboardFocus), "hwnd": hwnd,
                        "box": (r.left, r.top, r.right, r.bottom)})
        except Exception:
            continue
    seen, unique = set(), []
    for e in out:  # some apps (WhatsApp) list every element twice, at the same spot: "two search boxes" made every click on them unsure
        key = (e["name"], e["kind"], e["box"])
        if key not in seen:
            seen.add(key)
            unique.append(e)
    return unique


def picture():
    """JPEG of the active window only (never the whole desktop), plus its box for turning 0-1000 positions into pixels."""
    hwnd = target()
    _guard(hwnd)
    with _com():
        if any(e["secret"] for e in _scan(hwnd)):
            raise Blocked("There's a password box on that screen, so I won't take a picture of it.")
    img = _window_picture(hwnd)
    img.thumbnail((1280, 1280))
    b = io.BytesIO()
    img.save(b, "JPEG", quality=70)
    return base64.b64encode(b.getvalue()).decode()


def _window_picture(hwnd):
    """The window draws itself, so it can stay behind other windows."""
    l, t, r, b = _rect(hwnd)
    w, h = r - l, b - t
    g = ctypes.WinDLL("gdi32")
    for f in ("CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject"):
        getattr(g, f).restype = wintypes.HANDLE
    screen = ctypes.WinDLL("user32")
    screen.GetDC.restype = wintypes.HANDLE
    dc = wintypes.HANDLE(screen.GetDC(None))
    mem = wintypes.HANDLE(g.CreateCompatibleDC(dc))
    bmp = wintypes.HANDLE(g.CreateCompatibleBitmap(dc, w, h))
    g.SelectObject(mem, bmp)
    screen.PrintWindow(wintypes.HWND(hwnd), mem, 2)
    head = (ctypes.c_uint32 * 10)(40, w, ctypes.c_uint32(-h).value, 1 | 32 << 16)
    raw = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mem, bmp, 0, h, raw, head, 0)
    g.DeleteObject(bmp)
    g.DeleteDC(mem)
    screen.ReleaseDC(None, dc)
    return Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", 0, 1)


def _rect(hwnd):
    r = wintypes.RECT()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r))
    return r.left, r.top, r.right, r.bottom


# ---- doing ----
def _readback(label="Send", task=None):
    wrote = " ".join((task or _task or {}).get("typed", "").split())
    return f'Sending "{wrote[:300]}" now, yes?' if wrote else f'Pressing {label[:40]} now, yes?'


def _judge(label, yes, kind="", task=None):
    if kind == "link" and len(label) > 30:
        return  # a headline or search result, not an action button
    if NEVER.search(label):
        raise Blocked(f'"{label[:60]}" is one you press yourself. I don\'t pay, trade or delete.')
    said = (task or _task or {}).get("said", "")
    if not yes and not TOLD.search(said):
        for button, asked in ASKS:
            if button.search(label) and not asked.search(said):
                if asked.pattern.endswith(ALWAYS + ")"):
                    raise NeedsYes(_readback(label, task))
                raise NeedsYes(f'Should I press "{label[:60]}"? You never mentioned it.')


class Unsure(Exception):
    """No single clear match on the screen: let the model look."""

    def __str__(self):
        return f'Not sure which "{(self.args[0] if self.args else "that")[:40]}" is meant: there is not exactly one clear match on the screen.'


class _KI(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _MI(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG), ("data", wintypes.DWORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("extra", ctypes.c_size_t)]


class _U(ctypes.Union):
    _fields_ = [("ki", _KI), ("mi", _MI)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def _input(events):
    """One SendInput call is all-or-nothing: the user's own mouse can't slip in between move, down and up."""
    u32.SendInput(len(events), (_INPUT * len(events))(*events), ctypes.sizeof(_INPUT))


def _quiet(e, text=None):
    """Press a button, or fill a box, through Windows accessibility: works behind other windows and leaves the mouse alone."""
    _com()
    front = u32.GetForegroundWindow()
    u32.LockSetForegroundWindow(1)  # some apps jump to the front when pressed; keep the user's window where it is
    try:
        if (e["el"].CurrentName or "").strip().replace("\n", " ") != e["name"]:
            raise ValueError("The page changed. Call see again.")
        c = auto.Control.CreateControlFromElement(e["el"])
        if text is not None:
            v = c.GetPattern(auto.PatternId.ValuePattern)
            if not v or v.IsReadOnly:
                return False
            v.SetValue(text, waitTime=0)  # (the library naps 0.5 s after every action unless told not to)
            for _ in range(8):  # read it back: it is only done when the box really holds it
                if (v.Value or "").strip() == text.strip():
                    return True
                time.sleep(0.03)
            return False
        for pid, act in ((auto.PatternId.InvokePattern, "Invoke"), (auto.PatternId.TogglePattern, "Toggle"),
                         (auto.PatternId.SelectionItemPattern, "Select"), (auto.PatternId.ExpandCollapsePattern, "Expand")):
            p = c.GetPattern(pid)
            if p:
                getattr(p, act)(waitTime=0)  # no half-second nap: the window is checked for its change instead (settle)
                return True
        p = c.GetPattern(auto.PatternId.LegacyIAccessiblePattern)
        if p and p.DefaultAction:
            p.DoDefaultAction(waitTime=0)
            return True
    except ValueError:
        raise
    except Exception:
        pass  # not every app offers this; the mouse is the backup
    finally:
        u32.LockSetForegroundWindow(2)
        time.sleep(0.02)
        if front and front != e["hwnd"] and u32.GetForegroundWindow() == e["hwnd"]:
            keep = _last_hwnd
            _focus(front)
            globals()["_last_hwnd"] = keep
    return False


def _post(hwnd, x, y, double=False):
    """A click handed straight to the page in a browser-type window: works behind other windows, and the real mouse never moves."""
    if u32.IsIconic(hwnd):
        return False
    pages = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        name, r = ctypes.create_unicode_buffer(64), wintypes.RECT()
        u32.GetClassNameW(wintypes.HWND(h), name, 64)
        u32.GetWindowRect(wintypes.HWND(h), ctypes.byref(r))
        if name.value == "Chrome_RenderWidgetHostHWND" and u32.IsWindowVisible(wintypes.HWND(h)) and r.left <= x < r.right and r.top <= y < r.bottom:
            pages.append((h, r.left, r.top))
        return True

    u32.EnumChildWindows(wintypes.HWND(hwnd), each, 0)
    if not pages:
        return False
    h, left, top = pages[-1]
    front, keep = u32.GetForegroundWindow(), _last_hwnd
    u32.LockSetForegroundWindow(1)
    spot = wintypes.LPARAM((int(y - top) & 0xFFFF) << 16 | (int(x - left) & 0xFFFF))
    h = wintypes.HWND(h)
    u32.PostMessageW(h, 0x200, wintypes.WPARAM(0), spot)
    for down in (0x201, 0x203)[:2 if double else 1]:
        u32.PostMessageW(h, down, wintypes.WPARAM(1), spot)
        u32.PostMessageW(h, 0x202, wintypes.WPARAM(0), spot)
    for _ in range(12 if front and front != hwnd else 0):  # pages like to come forward when clicked: put the user's window back
        time.sleep(0.015)
        if u32.GetForegroundWindow() == hwnd:
            _focus(front)
            globals()["_last_hwnd"] = keep
            break
    u32.LockSetForegroundWindow(2)
    return True


def _owns(hwnd, x, y):
    """Is the spot really part of this window (or its own menu), and not something that just popped up over it?"""
    u32.WindowFromPoint.argtypes, u32.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
    u32.GetAncestor.argtypes, u32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    under = u32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not under:
        return False
    root = u32.GetAncestor(under, 2)
    return root == hwnd or u32.GetAncestor(under, 3) == hwnd or (not _title(root) and _proc(root)[0] == _proc(hwnd)[0])


def _press_mouse(x, y, hwnd, double=False, right=False):
    if not _owns(hwnd, x, y):  # the last look before the press
        raise ValueError("Another window is covering that spot, so I didn't click. Call see again.")
    back = _mouse()
    left, top, w, h = (u32.GetSystemMetrics(k) for k in (76, 77, 78, 79))  # all screens together
    move = _INPUT(0, _U(mi=_MI(int((x - left) * 65535 / (w - 1)), int((y - top) * 65535 / (h - 1)), 0, 0xC001, 0, 0)))
    down, up = ((8, 16) if right else (2, 4))
    press = [_INPUT(0, _U(mi=_MI(0, 0, 0, f, 0, 0))) for f in (down, up)]
    _input([move] + press * (2 if double else 1))
    time.sleep(0.04)
    u32.SetCursorPos(*back)  # put the user's mouse back where it was


def _element(i, quiet=False):
    if not isinstance(i, int) or not 0 <= i < len(_elements):
        raise ValueError("No element with that number. Call see first.")
    e = _elements[i]
    _hands_off(mouse=not quiet)
    if e["hwnd"] != target():
        raise ValueError("That element is in another window. Call see again.")
    if not u32.IsWindow(e["hwnd"]):
        raise ValueError("That window closed. Call see again.")
    _guard(e["hwnd"])
    if quiet:
        return e
    if not _focus(e["hwnd"]):
        raise ValueError("Windows wouldn't bring that window to the front.")
    with _com():  # is it still there? pages move, and something may cover it
        c, names = auto.ControlFromPoint(e["x"], e["y"]), []
        while c and len(names) < 6:
            names.append((c.Name or "").strip().replace("\n", " "))
            c = c.GetParentControl()
        inside = [n for n in names[:-2] if n]  # (the window and desktop at the end say nothing about the spot)
        if e["name"] and inside and e["name"] not in names:  # an app whose inner parts aren't reported at the pointer (WhatsApp) can't be checked here; _owns still guards the click
            raise ValueError(f'"{e["name"][:50]}" isn\'t under the pointer any more, so I didn\'t click. Call see again.')
    return e


REASONS = [(r"page (in this window )?changed", "page-changed"), (r"isn't under the pointer|covering that spot", "covered"), (r"No element with that number", "no-such-element"),
           (r"in another window", "other-window"), (r"window .*closed|That window closed", "window-closed"), (r"No text box is selected|not a text box|more than one", "no-text-box"),
           (r"wouldn't bring that window", "cant-focus"), (r"Nothing on the screen changed", "no-effect"), (r"took more than", "too-slow"), (r"Busy|using the mouse", "mouse-busy"),
           (r"Not allowed|I don't|stay out of|press yourself|for you to do", "blocked"), (r"user said no", "you-said-no"), (r"isn't exactly one|Unsure|not sure which", "not-sure-which"),
           (r"There's no app|No open window", "no-such-window"), (r"admin rights", "admin-window")]


def why(result):
    """A short code for why a step failed, from its message: so the log says what breaks without ever holding text from the screen."""
    first = (result or "").split("\n", 1)[0]
    for pattern, code in REASONS:
        if re.search(pattern, first, re.I):
            return code
    return "other"


def looks():
    """A fingerprint of the window, to tell whether a click really did something."""
    hwnd = target()
    with _com():
        try:
            return hwnd, u32.GetForegroundWindow(), _title(hwnd), tuple((e["kind"], e["name"], e["value"], e["on"], e["focus"] and e["kind"] in ("edit", "combo")) for e in _scan(hwnd))
        except Exception:
            return None


def click(element, double=False, right=False, yes=False):
    e = _element(element, quiet=True)
    _judge(e["name"], yes, e["kind"])
    if _task:
        _task["pressed"] = (e["name"], e["y"])
        _task["pressed_at"] = time.time()
    dead = (_task or {}).get("dead", set())  # pressed before in this task and nothing happened: now with the real mouse
    if (e["name"], e["y"]) in dead:
        pass
    elif not double and not right and _quiet(e) or not right and _post(e["hwnd"], e["x"], e["y"], double):
        return f'Pressed "{e["name"][:60]}".'
    e = _element(element)
    _press_mouse(e["x"], e["y"], e["hwnd"], double, right)
    return f'Clicked "{e["name"][:60]}".'


def _plainly(text):
    return re.sub(r"[^\w]+", " ", text.lower()).strip()


def _called(want, found):
    names = [_plainly(e["name"]) for e in found]
    hits = [i for i, n in enumerate(names) if n == want]
    if not hits and len(want) > 2:
        hits = [i for i, n in enumerate(names) if n.startswith(want + " ")] or [i for i, n in enumerate(names) if f" {want} " in f" {n} "]
    if not hits and len(want) > 4:
        hits = [i for i, n in enumerate(names) if difflib.SequenceMatcher(None, want, n).ratio() >= 0.85]
    one = []  # a button and the row around it are the same thing: keep the inner one
    for i in sorted(hits, key=lambda i: (found[i]["box"][2] - found[i]["box"][0]) * (found[i]["box"][3] - found[i]["box"][1])):
        l, t, r, b = found[i]["box"]
        if not any(l <= found[j]["x"] <= r and t <= found[j]["y"] <= b for j in one):
            one.append(i)
    return sorted(one)


def click_named(want, nth=0, yes=False):
    """Press the one thing on screen called this, without asking a model. Unsure if there isn't exactly one clear match."""
    global _elements
    _hands_off(mouse=False)
    said, hwnd, want = str(want).strip(), target(), _plainly(want)
    _guard(hwnd)
    names = list(dict.fromkeys([said, said.title(), said.capitalize(), *uicache.exact_names(_proc(hwnd)[1], want, _plainly)]))
    if not nth or nth == 1:  # the exact name asked for, or remembered: ask Windows for just that one
        try:
            with _com():
                direct = [e for e in _find_direct(hwnd, names) if e["kind"] not in ("text", "document", "edit")]
        except Exception:  # noqa: BLE001
            direct = []
        one = _called(want, direct)
        if len(one) == 1:
            _elements = direct
            return click(one[0], yes=yes)
    began = time.time()
    grace = 1.5 if _task and began - _task.get("pressed_at", 0) < 3 else 0.3  # just after a press the page may still be changing: wait for the button to appear; otherwise say so fast
    end = began + 2.5
    while True:
        with _com():
            everything = [e for e in _scan(hwnd) if e["name"]]
        found = [e for e in everything if e["kind"] not in ("text", "document", "edit")]
        one = _called(want, found)
        if not one:  # a label that is only text on the page, but can still be clicked
            plain = [i for i, e in enumerate(everything) if e["kind"] == "text" and _plainly(e["name"]) == want]
            if len(plain) == 1:
                found, one = everything, plain
        if one or (len(found) >= 8 and time.time() - began > grace) or time.time() > end:
            break
        time.sleep(0.03)  # only the title bar so far: the page is still coming
    if not one or (len(one) > 1 and not nth) or nth > len(one):
        raise Unsure(want)
    _elements = found
    return click(one[max(nth, 1) - 1], yes=yes)


def type_named(text, box="", yes=False):
    """Fill the box called this, or the only one there is."""
    global _elements
    _hands_off(mouse=False)
    hwnd, want = target(), _plainly(box)
    _guard(hwnd)
    with _com():
        found = [e for e in _scan(hwnd) if e["kind"] == "edit" and not ADDRESS_BAR.search(e["name"])]
    hits = [i for i, e in enumerate(found) if f" {want} " in f" {_plainly(e['name'])} "] if want else \
        [i for i, e in enumerate(found) if e["focus"]] or list(range(len(found)))
    if len(hits) != 1:
        raise Unsure(box or "text box")
    _elements = found
    return type_text(text, hits[0])


def type_in_edit(text, pick, clear=True, keys=True):
    """Type into the one text box that pick(element) accepts. For apps whose boxes are told apart by more than their name (a search box's name goes blank once it has text)."""
    global _elements
    _hands_off(mouse=False)
    hwnd = target()
    _guard(hwnd)
    with _com():
        found = _scan(hwnd)
    hits = [i for i, e in enumerate(found) if e["kind"] == "edit" and not ADDRESS_BAR.search(e["name"]) and pick(e)]
    if len(hits) != 1:
        raise Unsure("text box")
    _elements = found
    return type_text(text, hits[0], clear=clear, quiet=not keys)


def press_where(choose, yes=False, how="auto", label=None):
    """Press the one element that choose(found) points at (it returns an index into the scanned list, or None). For rows whose name carries more than the name
    (a chat row also has a time and the last message). how: "auto" (the quiet way first), "post" (a click sent to the window) or "mouse" (the real mouse,
    only while Pookie is not using it). label: what the element really is, for the safety check, when its name also holds somebody's text: a chat row carries the
    last message, and a "send" or "pay" in there is not a button."""
    global _elements
    _hands_off(mouse=False)
    hwnd = target()
    _guard(hwnd)
    with _com():
        found = _scan(hwnd)
    i = choose(found)
    if i is None:
        raise Unsure("that one")
    if label is not None:
        found[i] = {**found[i], "name": label}
    _elements = found
    if how == "auto":
        return click(i, yes=yes)
    e = _element(i, quiet=True)
    _judge(e["name"], yes, e["kind"])
    if how == "post":
        _post(e["hwnd"], e["x"], e["y"])
        return f'Clicked "{e["name"][:60]}".'
    e = _element(i, quiet=True)  # a row's name is longer than what sits under the pointer (its inner part), so the check is on the start of the name
    _hands_off(mouse=True)
    if not _focus(e["hwnd"]):
        raise ValueError("Windows wouldn't bring that window to the front.")
    # WhatsApp's XAML rows are not reported under the pointer at all: the real check is that the spot belongs to this window (in _press_mouse) and that the right chat then opened
    _press_mouse(e["x"], e["y"], e["hwnd"])
    return f'Clicked "{e["name"][:60]}".'


def click_at(x, y, what, yes=False):
    """For things with no readable label: x and y are 0-1000 across the last picture."""
    _hands_off(mouse=False)
    hwnd = target()
    _guard(hwnd)
    l, t, r, b = _rect(hwnd)
    px, py = l + (r - l) * min(max(x, 0), 1000) / 1000, t + (b - t) * min(max(y, 0), 1000) / 1000
    with _com():
        here = [e for e in _scan(hwnd) if e["box"][0] <= px < e["box"][2] and e["box"][1] <= py < e["box"][3] and e["kind"] != "document"]
    here.sort(key=lambda e: (e["box"][2] - e["box"][0]) * (e["box"][3] - e["box"][1]))
    _judge(" ".join(e["name"][:80] for e in here[:3]) + f" {what}", yes)
    if _post(hwnd, px, py):
        return f"Clicked {what}."
    _hands_off()
    _focus(hwnd)
    with _com():
        c = auto.ControlFromPoint(int(px), int(py))
        real = []
        while c and len(real) < 4:  # an icon inside a button: the button's own name counts too
            if not real or c.ControlType in (50000, 50005, 50007, 50011, 50031):
                real.append((c.Name or "").strip()[:80])
            c = c.GetParentControl()
    _judge(f"{' '.join(real)} {what}", yes)
    _press_mouse(px, py, hwnd)
    return f"Clicked {what}."


def _wait_edit_focus(secs=0.4):
    """After clicking a box: until a text box really has the keyboard focus (instead of a fixed pause)."""
    end = time.time() + secs
    while time.time() < end:
        try:
            with _com():
                f = auto.GetFocusedControl()
                if f and f.ControlTypeName in ("EditControl", "ComboBoxControl", "DocumentControl"):
                    return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.02)
    return False


def _only_edit(hwnd):
    """The element number of the one text box in the window (not an address or secret box), or None if there are none or several."""
    global _elements
    with _com():
        found = _scan(hwnd)
    edits = [e for e in found if e["kind"] == "edit" and not e["secret"] and not ADDRESS_BAR.search(e["name"]) and not SECRET_FIELD.search(e["name"])]
    if len(edits) != 1:
        return None
    _elements = found
    return found.index(edits[0])


def type_text(text, element=None, clear=False, quiet=True):
    text = str(text)[:3000]
    if _task:
        _task["typed"] = text
    quiet = quiet and _proc(target())[1] != "whatsapp.root.exe"  # WhatsApp shows a value set quietly but never uses it: real keys there
    if element is not None:
        e = _element(element, quiet=True)
        if e["kind"] not in ("edit", "combo", "document"):
            raise ValueError(f'Element {element} is a {e["kind"]}, not a text box. Pick an edit element.')
        if e["secret"] or SECRET_FIELD.search(e["name"]):
            raise Blocked("I don't type passwords, codes or card numbers. Please type that one yourself.")
        if ADDRESS_BAR.search(e["name"]):
            raise ValueError("Use open_url or search_web instead of typing in the address bar.")
        if quiet and (clear or not e["value"]) and "\n" not in text and _quiet(e, text):
            return "Typed it."
        e = _element(element)
        _press_mouse(e["x"], e["y"], e["hwnd"])
        _wait_edit_focus()
        clicked = True
    else:
        clicked = False
        _hands_off()
    hwnd = target()
    _guard(hwnd)
    if not _focus(hwnd):
        raise ValueError("Windows wouldn't bring that window to the front.")
    with _com():
        f = auto.GetFocusedControl()
        name = (f.Name or "") if f else ""
        if f and (getattr(f, "IsPassword", False) or SECRET_FIELD.search(name)):
            raise Blocked("That's a password or code box. Please type that one yourself.")
        if ADDRESS_BAR.search(name):
            raise ValueError("Use open_url or search_web instead of typing in the address bar.")
        kind = f.ControlTypeName if f else ""
        in_browser = _proc(hwnd)[1] in ("brave.exe", "chrome.exe", "msedge.exe", "firefox.exe")
        if not clicked and kind not in ("EditControl", "ComboBoxControl") and not (kind == "DocumentControl" and not in_browser):
            # otherwise letters act as shortcuts (e archives a mail) and a space presses a button: so find the box instead of typing blind
            pick = _only_edit(hwnd)
            if pick is not None:
                return type_text(text, element=pick, clear=clear, quiet=quiet)
            raise ValueError("No text box is selected, and there is more than one (or none). Call see, then give the number of the edit element.")
    if clear:
        _combo("ctrl+a")
    if u32.GetForegroundWindow() != hwnd:
        raise Busy
    held = _held()
    _keys_in(text, hwnd, 0.004)
    if held is not None and not _arrived(text, held):  # a busy window (a long note) garbles fast keys: take it back and type it slowly
        log.info("typing came out wrong: once more, slowly")
        _combo("ctrl+z")
        time.sleep(0.3)
        if _held() != held:
            raise ValueError("The text came out wrong in that window. Look at it before going on.")
        _keys_in(text, hwnd, 0.03)
        if not _arrived(text, held):
            raise ValueError("The text came out wrong in that window. Look at it before going on.")
    return "Typed it."


def _keys_in(text, hwnd, gap):
    rest = _mouse()
    for line_no, line in enumerate(text.replace("\r", "").split("\n")):
        if line_no:
            _combo("shift+enter")  # a new line, never an accidental send
        for ch in line:  # one letter at a time: several at once came out as "hello yyyyyyyyyy" in a long note
            here = _mouse()
            if u32.GetForegroundWindow() != hwnd or abs(here[0] - rest[0]) + abs(here[1] - rest[1]) > 12:
                raise Busy  # never spill text into another window or box
            data = ch.encode("utf-16-le")
            codes = [int.from_bytes(data[k:k + 2], "little") for k in range(0, len(data), 2)]
            _input([_INPUT(1, _U(ki=_KI(0, c, 4 | f, 0, 0))) for c in codes for f in (0, 2)])
            time.sleep(gap)


def _held():
    """All the text in the box that has the keyboard, or None if it can't be read."""
    with _com():
        try:
            c = auto.GetFocusedControl()
            if not c or c.IsPassword or c.ControlTypeName not in ("EditControl", "DocumentControl"):
                return None
            t = c.GetPattern(auto.PatternId.TextPattern)
            if t:
                return t.DocumentRange.GetText(200_000)
            v = c.GetPattern(auto.PatternId.ValuePattern)
            return v.Value if v else None
        except Exception:  # noqa: BLE001
            return None


def _arrived(text, before):
    """Is the typed text now there (more often than before)? Spaces and line ends are written differently by some apps, and some correct quotes: compared by letters and digits."""
    bare = lambda t: re.sub(r"[\W_]+", "", t).lower()  # noqa: E731
    want = bare(text)
    if not want:
        return True
    was = bare(before).count(want)
    for _ in range(12):
        now = _held()
        if now is None or bare(now).count(want) > was or bare(now) == want:
            return True
        time.sleep(0.08)
    return False


def _combo(keys):
    codes = [VK.get(k) or (ord(k.upper()) if len(k) == 1 and k.isalnum() else None) for k in keys.split("+")]
    if None in codes:
        raise ValueError(f"I don't know the key {keys}.")
    for c in codes:
        u32.keybd_event(c, 0, 0, 0)
    for c in reversed(codes):
        u32.keybd_event(c, 0, 2, 0)
    time.sleep(0.02)


def press_keys(keys, times=1, yes=False):
    keys = str(keys).lower().replace(" ", "").replace("control", "ctrl").replace("return", "enter")
    parts = keys.split("+")
    times = min(max(int(times or 1), 1), 25)
    if keys not in MEDIA:
        hwnd = target()
        if "win" in parts:
            if keys not in OK_WIN:
                raise Blocked("I don't use that Windows shortcut.")
        else:
            _hands_off()
            _guard(hwnd)
            if not _focus(hwnd):
                raise ValueError("Windows wouldn't bring that window to the front.")
        if "delete" in parts:
            raise Blocked("I don't delete things. That one is yours.")
        if "enter" in parts and not yes:
            with _com():
                f = auto.GetFocusedControl()
                name = (f.Name or "") if f else ""
            said = (_task or {}).get("said", "")
            if OUTBOX.search(_title(hwnd) + " " + _proc(hwnd)[1]) and not SEARCH_BOX.search(name) and not TOLD.search(said):
                raise NeedsYes(_readback())
    for _ in range(times):
        _combo(keys)
    return f"Pressed {keys}" + (f" {times} times." if times > 1 else ".")


def selection():
    """The text the user has selected in their window: asked from the window itself, or copied with Ctrl+C when it can't say. "" when nothing is selected."""
    hwnd = target()
    _guard(hwnd)
    if not _focus(hwnd):
        raise ValueError("Windows wouldn't bring that window to the front.")
    with _com():
        try:
            c = auto.GetFocusedControl()
        except Exception:  # noqa: BLE001
            c = None
        if c and (c.IsPassword or SECRET_FIELD.search(c.Name or "")):
            raise Blocked("That's a password or code box, so I didn't read it.")
        for _ in range(8):
            if not c:
                break
            try:
                t = c.GetPattern(auto.PatternId.TextPattern)
                got = "\n".join(r.GetText(20_000) for r in t.GetSelection()) if t else ""
                if got.strip():
                    return got
                c = c.GetParentControl()
            except Exception:  # noqa: BLE001
                break
    before = u32.GetClipboardSequenceNumber()
    press_keys("ctrl+c")
    for _ in range(10):
        time.sleep(0.05)
        if u32.GetClipboardSequenceNumber() != before:  # nothing selected: the clipboard is not touched, and old text there is never taken for the selection
            time.sleep(0.05)
            return copied()
    return ""


def copied():
    """The text on the clipboard."""
    return auto.GetClipboardText() or ""


def scroll(direction="down", amount=5):
    _hands_off(mouse=False)
    hwnd = target()
    _guard(hwnd)
    l, t, r, b = _rect(hwnd)
    for _ in range(min(max(int(amount), 1), 20)):  # a wheel message straight to the window: no mouse needed
        u32.PostMessageW(wintypes.HWND(hwnd), 0x20A, wintypes.WPARAM(((120 if direction == "up" else -120) & 0xFFFF) << 16),
                         wintypes.LPARAM((((t + b) // 2) << 16) | (((l + r) // 2) & 0xFFFF)))
        time.sleep(0.02)
    return f"Scrolled {direction}."


def switch_window(name):
    best = _best_window(name)
    if not best:
        return "No open window matches. Open windows: " + "; ".join(t[:50] for _, t, e in windows()[:12] if not PRIVATE.search(t) and not privacy.match(t, e))
    _guard(best[0])
    _focus(best[0])
    return f"Switched to {best[1][:80]}."


def _best_window(name, own=False):
    """The open window that fits this name best: the app itself before a page or chat that only mentions it ("WhatsApp" was once the Claude window whose title held that word).
    own: only the app's own window, never one that merely has the word in its title."""
    want = name.lower().strip()
    short = want.replace(" ", "")

    def rank(w):
        title, exe = w[1].lower().strip(), str(w[2]).lower()
        app = exe.rsplit(".exe", 1)[0].split(".root")[0]
        if title == want or app == short:
            return 0
        if short in exe or re.search(rf"[-\u2013\u2014|] {re.escape(want)}$", title) and exe not in BLOCK_APPS:
            return 1
        return 2 if want in title and not own and exe not in BLOCK_APPS else 9
    return min((w for w in windows() if rank(w) < 9), key=rank, default=None)


def load_apps():
    global _apps
    if _apps is None:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
                             capture_output=True, creationflags=0x08000000, timeout=25).stdout.decode("utf-8", "replace")
        _apps = {a["Name"]: a["AppID"] for a in json.loads(out)}
    return _apps


def find_app(name, exact=False):
    """The Start menu name that fits best. exact: only a clear match, for commands done without thinking."""
    names, want = {n.lower(): n for n in load_apps()}, name.lower().strip()
    hit = want if want in names else next((n for n in sorted(names, key=len) if n.startswith(want)), None)
    if not hit and not exact:
        hit = next((n for n in sorted(names, key=len) if re.search(rf"\b{re.escape(want)}\b", n)), None) \
        or next(iter(difflib.get_close_matches(want, names, 1, 0.75)), None)
    return names.get(hit)


def open_app(name):
    """Opens an app from the Start menu list only; never a command line."""
    found = find_app(name)
    if not found:
        return f"There's no app called {name} in the Start menu. If it's a website, use open_url."
    if re.search(r"uninstall|powershell|command prompt|terminal|registry", found, re.I):
        raise Blocked(f"I don't open {found}. Please open it yourself.")
    open_already = _best_window(found, own=True)
    if open_already:
        _focus(open_already[0])
        return f"{found} was already open, so I brought it to the front."
    before, had = u32.GetForegroundWindow(), {w[0] for w in windows()}
    subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + _apps[found]])
    _wait_new(before, had=had)
    return f"Opened {found}."


def _wait_new(before, secs=7, had=None):
    end = time.time() + secs
    while time.time() < end and u32.GetForegroundWindow() in (before, 0, None):
        time.sleep(0.05)
        new = [w[0] for w in windows() if w[0] not in had] if had is not None else []
        if new:  # it opened behind: bring it up instead of waiting for it to do so
            time.sleep(0.15)
            _focus(new[0])
            break
    note_foreground()


def open_url(url, said="", yes=False):
    if "://" not in url:
        url = "https://" + url
    p = urlparse(url)
    host = (p.hostname or "").removeprefix("www.")
    if p.scheme not in ("http", "https") or not host or p.username:
        raise Blocked("I only open normal web addresses.")
    known = any(host == k or host.endswith("." + k) for k in KNOWN_HOSTS)
    named = host in said.lower() or (len(host.split(".")[0]) > 2 and host.split(".")[0] in said.lower().replace(" ", ""))
    if not yes and not (known or named) and len(p.query) > 120:  # a page could try to smuggle text out in a long address
        raise NeedsYes(f"Should I open {host}? The address carries a lot of extra text.")
    before = _title(u32.GetForegroundWindow())
    webbrowser.open(url)
    end = time.time() + 7
    while time.time() < end and _title(u32.GetForegroundWindow()) == before:
        time.sleep(0.05)
    return f"Opened {host}."


def search_web(query, site="google"):
    q = quote_plus(str(query)[:200])
    return open_url({"youtube": f"https://www.youtube.com/results?search_query={q}", "maps": f"https://www.google.com/maps/search/{q}",
                     "amazon": f"https://www.amazon.in/s?k={q}"}.get(site, f"https://www.google.com/search?q={q}"))
