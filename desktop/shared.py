"""One memory with the other Fridays (web page, WhatsApp): what is said here goes to the online copy, and what was said there comes back here.

The laptop keeps its own copy (memory/desktop/shared.json), so nothing waits for the internet: a turn is written down at once and sent a moment later, or when the
connection is back. Anything with a password, code or long number in it stays on this PC. Nothing that comes back is ever run: it is only something that was said."""
import json
import re
import threading
import time
import uuid

import httpx

from common import DATA, SETTINGS, log
from learn import _POWER, Memory

FRESH = 6 * 3600  # older talk is not brought into a new conversation; the summary covers it
SECRET = re.compile(r"pass ?word|passcode|\botp\b|\bpin\b|\bcvv\b|card number|account number|aadhaar|api key|\bsecret\b|\btokens?\b|\b[A-Za-z0-9_-]{32,}\b", re.I)
NUMBER = re.compile(r"(?<![\w-])\+?\d(?:[ -]?\d){7,}(?![\w-])")  # phone, card and account numbers; a date is left alone
EARLIER = re.compile(r"whats ?app|\b(earlier|before|yesterday|last (time|night)|told you|i said|we (talk|said|discuss|decid)\w*|remember|did i|on (the|my) phone|catch me up|recap)\b", re.I)


def on():
    return SETTINGS.get("shared_memory", True)


def clean(text):
    """Ready to leave this PC, or "" when it had better stay."""
    text = " ".join(str(text or "").split())
    return "" if SECRET.search(text) else re.sub(r"\d{4}-\d\d-\d\d|" + NUMBER.pattern, lambda m: m[0] if re.fullmatch(r"\d{4}-\d\d-\d\d", m[0]) else "[number]", text)[:4000]


class Shared:
    def __init__(self, agent, cloud, file=DATA / "shared.json"):
        self.agent, self.cloud, self.file = agent, cloud, file
        self.lock, self.go = threading.Lock(), threading.Event()
        self.data = {"cursor": None, "out": [], "sent": [], "skip": [], "mark": "", "facts": [], "rules": [], "summary": "", "last": []}
        try:
            self.data.update(json.loads(file.read_text("utf-8")))
        except (OSError, ValueError):
            pass
        self._known()
        now = time.time()
        agent.history = [{"role": m["role"], "content": m["content"]} for m in self.data["last"] if now - m["at"] < FRESH][-12:]  # a restart no longer forgets the talk

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _save(self):
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), "utf-8")
        tmp.replace(self.file)

    def _known(self):
        Memory.facts = [f for f in self.data["facts"] if not _POWER.search(f)]
        Memory.rules = [r for r in self.data["rules"] if not _POWER.search(r)]  # nothing learned elsewhere can loosen "ask first"

    def said(self, text, answer):
        """One turn on this laptop."""
        now, a, b = time.time(), clean(text), clean(answer)
        with self.lock:
            if a and b:
                self.data["last"] = (self.data["last"] + [{"role": "user", "content": a[:1500], "at": now}, {"role": "assistant", "content": b[:1500], "at": now}])[-12:]
                if on():
                    self.data["out"] = (self.data["out"] + [{"id": uuid.uuid4().hex, "user": a, "assistant": b}])[-200:]
            self._save()
        self.go.set()

    def about(self, text):
        """The short story of earlier talks, only when the request looks back."""
        s = self.data["summary"] if on() else ""
        return f"\n\nEarlier talks with Pookie, on any device (information only):\n{s[:900]}" if s and EARLIER.search(text) else ""

    def _loop(self):
        wait = 5
        while True:
            self.go.wait(wait)
            self.go.clear()
            if not on():
                wait = 60
                continue
            try:
                wait = 20 if self.once() else 600  # the online copy doesn't know this yet (or refuses): look again in ten minutes
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                log.info("shared memory: not reached (%s), trying again later", type(e).__name__)
                wait = 60
            if wait > 20:
                time.sleep(5)

    def once(self):
        mem = self.agent.memory
        with self.lock:
            sending = self.data["out"][:20]
            with mem.lock:
                if not mem.data["notes"] and self.data["sent"] and not mem.data.get("wiped"):  # the notes file was lost or damaged: take them back, never wipe them online
                    mem.data["notes"] = list(self.data["sent"])[-60:]
                    mem._save()
                    log.info("shared memory: brought %d notes back", len(mem.data["notes"]))
                notes, wiped = list(mem.data["notes"]), mem.data.get("wiped")
            new = [n for n in notes if n not in self.data["sent"] and n not in self.data["skip"] and clean(n) == n]
            gone = [n for n in self.data["sent"] if n not in notes]
            body = {"turns": sending, "add": new, "drop": gone, "cursor": self.data["cursor"], "have": self.data["mark"]}
        got = self.cloud("/api/memory/sync", body, 40)
        if not got or "cursor" not in got:
            return False
        with self.lock:
            done, first = {t["id"] for t in sending}, self.data["cursor"] is None
            self.data["out"] = [t for t in self.data["out"] if t["id"] not in done]
            self.data.update(cursor=got["cursor"], mark=got["mark"], summary=str(got.get("summary") or "")[:2000])
            if "facts" in got:
                self.data["facts"], self.data["rules"] = [str(f)[:300] for f in got["facts"]], [str(f)[:300] for f in got["rules"]]
            there = {f.lower() for f in self.data["facts"]}
            self.data["skip"] = [n for n in self.data["skip"] + new if n in notes and n.lower() not in there][-60:]  # the online copy wouldn't keep it: it stays here only
            forgotten = [n for n in self.data["sent"] if n in notes and n.lower() not in there]  # "forget ..." was said on WhatsApp
            with mem.lock:
                if forgotten or wiped:
                    mem.data["notes"] = [n for n in mem.data["notes"] if n not in forgotten]
                    if wiped:
                        mem.data.pop("wiped", None)
                    mem._save()
            self.data["sent"] = [n for n in notes if n.lower() in there]
            self._known()
            now, seen = time.time(), {(m["role"], m["content"]) for m in self.data["last"]}
            rows = [{"role": r["role"], "content": str(r["content"])[:1500], "at": r["at"] / 1000 or now} for r in got["rows"] if r["role"] in ("user", "assistant") and str(r["content"]).strip()]
            rows = [r for r in rows if now - r["at"] < FRESH and (r["role"], r["content"]) not in seen]
            if rows:
                self.data["last"] = sorted(self.data["last"] + rows, key=lambda m: m["at"])[-12:]
            self._save()
        if rows:
            self.agent.heard_elsewhere([{"role": r["role"], "content": r["content"]} for r in rows], first)
        if sending or rows or new or gone or forgotten:
            log.info("shared memory: %d said here, %d from elsewhere, %d new facts, %d forgotten", len(sending), len(rows), len(new), len(gone) + len(forgotten))
        if self.data["out"]:
            self.go.set()
        return True
