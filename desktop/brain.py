"""How Friday picks and keeps her AI models (Phase 2). Everything here is plain logic with no network of its own, so it can be tested with fakes.

- cooldown(): how long a model rests after a failure (rate limit, overload, timeout, refused connection, bad request), reading "retry after" when given.
- classify() / pick_tools(): what kind of request this is, from keywords; only the tools for that kind go to the model.
- fit(): keeps one request under a size limit by trimming old history and long tool output, never the system prompt or the newest message.
- Sentences / sse_deltas(): turn a streamed answer into whole sentences to speak while the rest is still being written.
- Brain: keeps FreeLLMAPI running: checks it every 30 seconds and starts it again if it is down."""
import json
import re
import time

# ---------------------------------------------------------------- cooldowns
LOCAL_DOWN = 90      # FreeLLMAPI itself is not answering: every model on it rests
REMOTE_DOWN = 10     # a refused connection to an online service (the Wi-Fi blinked)


def cooldown(err, retry_after=None, body=""):
    """Seconds a model should rest, from what went wrong. err: a status code as text ("429") or an error name ("ReadTimeout")."""
    if retry_after:
        try:
            return min(max(float(retry_after), 1.0), 300.0)
        except (TypeError, ValueError):
            pass
    m = re.search(r"retry[^0-9]{0,20}(\d{1,3})\s*(?:s|sec)", body or "", re.I)
    at = re.search(r'"retryAtMs":\s*(\d{13})', body or "")
    if err == "429" and at:  # the gateway says when; asked again after a minute anyway, it costs it nothing
        return min(max(int(at[1]) / 1000 - time.time(), 3.0), 60.0)
    if err == "429":
        return float(m.group(1)) if m else (30.0 if "exhausted" in (body or "").lower() else 20.0)
    if err in ("502", "503", "504", "529"):
        return 60.0
    if err in ("ReadTimeout", "WriteTimeout", "PoolTimeout", "TimeoutException", "empty answer", "RemoteProtocolError", "ReadError"):
        return 45.0
    if err in ("ConnectError", "ConnectTimeout"):
        return float(REMOTE_DOWN)
    if err == "413":
        return 120.0
    if err in ("400", "422"):  # this one request was wrong, not the model
        return 5.0
    if err in ("401", "403"):
        return 300.0
    return 60.0


# ---------------------------------------------------------------- what kind of request is it
MUSIC = re.compile(r"\b(play|song|songs|music|spotify|playlist|album|volume|mute|louder|quieter|pause|skip|next track|lofi)\b", re.I)
MESSAGING = re.compile(r"\b(whatsapp|message|text|email|e-mail|mail|dm|reply|send|call|phone|ring|dial|linkedin|instagram)\b", re.I)
FILES = re.compile(r"\b(file|files|folder|folders|document|documents|pdf|download|downloads|desktop|pictures|photos|rename|organi[sz]e|invoice|invoices|spreadsheet|csv|vault)\b", re.I)
ACCOUNTS = re.compile(r"\b(calendar|reminder|reminders|schedule|meeting|inbox|drive|notes?|weather|news|score|stocks?)\b", re.I)
PC = re.compile(r"\b(open|launch|click|press|type|scroll|close|switch|go to|search|find|look up|fill|zoom|window|tab|page|screen|app|browser|website|youtube)\b", re.I)
QUESTION = re.compile(r"^\W*(what|who|when|where|why|how|is|are|can you tell|do you|does|tell me|explain|define|meaning of)\b", re.I)

# which tools each kind of request gets (always: see, ask_friday, start_job, learn, tell_claude so nothing is ever stuck)
ALWAYS = {"see", "ask_friday", "schedule", "start_job", "learn", "tell_claude", "copy_text"}
GROUPS = {
    "music": ALWAYS | {"play", "press_keys", "open_app", "switch_window", "click"},
    "messaging": ALWAYS | {"open_app", "click", "type_text", "press_keys", "switch_window", "call_whatsapp", "send_whatsapp", "show_page", "look"},
    "files": ALWAYS | {"files", "open_app", "click", "type_text", "press_keys", "switch_window"},
    "accounts": ALWAYS | {"open_app", "open_url", "search_web"},
    "pc": ALWAYS | {"open_app", "open_url", "search_web", "look", "click", "click_at", "type_text", "press_keys", "scroll", "switch_window", "show_page", "play", "files"},
}
KINDS = ("music", "messaging", "files", "accounts", "pc", "question")


def classify(text):
    """One of KINDS from keywords alone, or None when it isn't clear (then a small model decides). No AI call."""
    t = text or ""
    hits = [k for k, rx in (("music", MUSIC), ("messaging", MESSAGING), ("files", FILES), ("accounts", ACCOUNTS)) if rx.search(t)]
    if len(hits) == 1:
        return hits[0]
    if not hits and PC.search(t):
        return "pc"
    if not hits and QUESTION.match(t):
        return "question"
    return None


def pick_tools(kind, tools, allow_call=False, allow_send=False):
    """Only the tools this kind of request needs (all of them when the kind is unknown). tools: the full TOOLS list.
    Calling and sending are offered only when Pookie's own words ask for them."""
    names = GROUPS.get(kind)
    out = [t for t in tools if names is None or t["function"]["name"] in names]
    for gated, ok in (("call_whatsapp", allow_call), ("send_whatsapp", allow_send)):
        if ok and names is not None and not any(t["function"]["name"] == gated for t in out):
            out += [t for t in tools if t["function"]["name"] == gated]
        if not ok:
            out = [t for t in out if t["function"]["name"] != gated]
    return out


# ---------------------------------------------------------------- request size
def _size(m):
    c = m.get("content")
    n = len(c) if isinstance(c, str) else sum(len(json.dumps(p)) for p in (c or []))
    return n + len(json.dumps(m.get("tool_calls") or ""))


def fit(messages, limit=16000, tool_cap=1500):
    """Under `limit` characters: long tool results are cut to `tool_cap`, then the oldest history goes first. The system prompt and the newest message stay;
    a tool result always stays with the assistant message that asked for it (or both go), and the request being worked on is never dropped (it was: she forgot halfway what was asked)."""
    msgs = [dict(m) for m in messages]
    for m in msgs:
        if m.get("role") == "tool" and isinstance(m.get("content"), str) and len(m["content"]) > tool_cap:
            m["content"] = m["content"][:tool_cap] + " …(cut)"
    total = sum(_size(m) for m in msgs)
    i = 1 if msgs and msgs[0].get("role") == "system" else 0
    asked = [k for k, m in enumerate(msgs) if m.get("role") == "user"]
    pin = next((k for k in reversed(asked) if "[Active window:" in str(msgs[k].get("content"))), None)
    pin = msgs[pin] if pin is not None else None
    while total > limit and len(msgs) - i > 2:
        if msgs[i] is pin:  # what comes after it goes, oldest first
            i += 1
            continue
        gone = msgs.pop(i)
        total -= _size(gone)
        if gone.get("role") == "assistant" and gone.get("tool_calls"):
            while len(msgs) - i > 2 and msgs[i].get("role") == "tool":  # its results would be orphans
                total -= _size(msgs.pop(i))
        while len(msgs) - i > 2 and msgs[i].get("role") == "tool":
            total -= _size(msgs.pop(i))
    return msgs


# ---------------------------------------------------------------- streamed answers, spoken sentence by sentence
class Sentences:
    """Feed it pieces of text as they stream in; it hands back each sentence as soon as the next one begins (or at the end)."""
    END = re.compile(r"(?<=[.!?।])\s+(?=[\"'(\[]?[A-ZÀ-ɏऀ-ॿ0-9])|\n\n")

    def __init__(self, min_len=12):
        self.buf, self.min_len = "", min_len

    def feed(self, piece):
        self.buf += piece
        out = []
        while True:
            m = self.END.search(self.buf)
            if not m or m.start() < self.min_len:
                if m and m.start() < self.min_len:
                    m2 = self.END.search(self.buf, m.end())  # too short to speak alone ("Hi."): join it to the next one
                    if m2:
                        out.append(self.buf[:m2.start()].strip())
                        self.buf = self.buf[m2.end():]
                        continue
                return out
            out.append(self.buf[:m.start()].strip())
            self.buf = self.buf[m.end():]

    def rest(self):
        out, self.buf = self.buf.strip(), ""
        return out


def sse_deltas(lines):
    """Text pieces from the lines of a streamed chat answer ("data: {...}"). Stops at [DONE]. Tool-call pieces are reported as None so the caller can give up."""
    for raw in lines:
        line = raw.strip() if isinstance(raw, str) else raw.decode("utf-8", "ignore").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        try:
            delta = json.loads(data)["choices"][0].get("delta", {})
        except (ValueError, KeyError, IndexError):
            continue
        if delta.get("tool_calls"):
            yield None
        elif delta.get("content"):
            yield delta["content"]


# ---------------------------------------------------------------- keeping FreeLLMAPI alive
class Brain:
    """Checks the local model gateway every `every` seconds. Down: start it (minimised); stuck (running but not answering for `stuck` checks in a row): stop and start it.
    probe() -> True if it answers; running() -> True if its process exists; launch() starts it; kill() stops it. All passed in, so tests never touch the real one."""

    def __init__(self, probe, running, launch, kill, log=lambda *a: None, clock=time.time, every=30, grace=60, stuck=3, max_starts=3, window=600):
        self.probe, self.running, self.launch, self.kill, self.log, self.clock = probe, running, launch, kill, log, clock
        self.every, self.grace, self.stuck, self.max_starts, self.window = every, grace, stuck, max_starts, window
        self.misses, self.starts, self.quiet_until = 0, [], 0.0

    def check(self):
        """One health check. Returns what it did: "ok", "waiting", "started", "restarted" or "gave up"."""
        now = self.clock()
        if now < self.quiet_until:
            return "waiting"
        if self.probe():
            self.misses = 0
            return "ok"
        self.misses += 1
        alive = self.running()
        if alive and self.misses < self.stuck:
            return "waiting"  # starting up, or a hiccup
        self.starts = [t for t in self.starts if now - t < self.window]
        if len(self.starts) >= self.max_starts:
            self.quiet_until = now + self.window
            self.log("FreeLLMAPI keeps going down: not starting it again for a while")
            return "gave up"
        if alive:
            self.kill()
        self.launch()
        self.starts.append(now)
        self.misses = 0
        self.quiet_until = now + self.grace  # give it time to come up
        self.log("FreeLLMAPI was %s: started it" % ("stuck" if alive else "down"))
        return "restarted" if alive else "started"
