"""Friday's floating orb: say "Hey Friday" to start talking and "stop" to end, or click it. Start it with pythonw bubble.py"""
import ctypes
import faulthandler
import os
import queue
import random
import re
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk

import httpx

from common import DATA, ENV, SETTINGS, log, save_settings


def guard():
    """Keeps Friday alive: opens her, and opens her again if she crashes. Closing her from the menu ends this too."""
    falls = []
    while True:
        began = time.time()
        code = subprocess.call([sys.executable, os.path.abspath(__file__), "--orb"], cwd=os.path.dirname(os.path.abspath(__file__)))
        if code == 0:
            return
        falls = [t for t in falls if time.time() - t < 600] + [time.time()]
        log.warning("the orb stopped by itself (%s) after %d s", hex(code & 0xFFFFFFFF), time.time() - began)
        if code not in (-1, 1, 15, 0xFFFFFFFF):  # those mean somebody ended the process on purpose
            import notes
            notes.write("crash", f"code {hex(code & 0xFFFFFFFF)} after {time.time() - began:.0f} seconds; see memory/desktop/crash.log")
        if len(falls) > 5:
            log.warning("it keeps crashing, so I'm leaving it closed")
            return
        time.sleep(2)


if __name__ == "__main__" and "--orb" not in sys.argv:  # the guard stays tiny: none of the heavy parts are loaded
    guard()
    sys.exit(0)

ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels, so clicks land where the screen says

import numpy as np  # noqa: E402

import hands  # noqa: E402
import quick  # noqa: E402
import voice_id  # noqa: E402
import web  # noqa: E402
from agent import ACCOUNTS, DAY, Agent  # noqa: E402
from blob import BANDS, COLORS, SIZE, Blob  # noqa: E402
from captions import Captions, Layer  # noqa: E402
from jobs import START, Jobs  # noqa: E402
from livebar import LiveBar  # noqa: E402
import jobspanel  # noqa: E402
import phone as phonebook  # noqa: E402
import privacy  # noqa: E402
import remote  # noqa: E402
import schedule  # noqa: E402
import shared  # noqa: E402
import wasend  # noqa: E402
import words  # noqa: E402
from stoprules import log_stop, needs_restart  # noqa: E402
from voice import CANCEL, NO, YES, Ears, Mouth, learn, stops, yesno  # noqa: E402

ABOUT_IT = re.compile(r"^\W*(no+|nope|not (that|this|the|there)|instead|also|and (also|then)|actually|wait|i mean|i meant|the other|wrong|faster|hurry|yes|yeah|use|with|without|in (the )?(brave|chrome|edge))\b", re.I)
LEARN_ME = re.compile(r"\b(learn|remember|recogni[sz]e|save|only listen to|only obey) (only )?my voice\b|\bonly (listen to|obey) me\b", re.I)
GREETINGS = ["Yes, Pookie?", "I'm up.", "Here, Pookie.", "Listening."]
FILLERS = ["One sec.", "Let me check.", "On it."]


# A task she mentions (not a direct action on the screen) runs in the background by default, so the windows aren't pulled up and she can keep talking.
TASK_WORDS = re.compile(r"\b(research|find (me |out )?(\w+ ){1,5}(on|about|for|from|in|at|who|that|which)|look (up|for)|compare|collect|gather|summari[sz]e|organi[sz]e|clean (up|out)|download|build|monitor|keep an eye|"
                        r"fill (in|out)|apply (to|for)|scrape|analy[sz]e|set up|sign up|rename|sort|export|prepare|shortlist|lead generation|find leads|generate leads)\b", re.I)
DIRECT = re.compile(r"\b(open|launch|click|press|tap|type (it|this|that|here|in|into)|scroll|play|pause|resume|skip|volume|mute|close|switch|go (to|back)|show me|this|here|screen|window|tab|zoom|copy|paste|undo|minimi[sz]e|maximi[sz]e|louder|quieter|next|previous|stop|right now|in front of me)\b", re.I)
# "actually, do X instead", "scratch that, X": the new request replaces the running one
SUPERSEDE = re.compile(r"^\W*(?:no\W+|okay\W+|ok\W+|wait\W+|hold on\W+)*(actually|instead|scratch that|forget (?:that|it)|never ?mind|change of plan|cancel that|drop that)\b[,.\s]*(.+)$", re.I)
def route_busy(text, running, most):
    """A new request while Friday is busy: "job" (it runs alongside, in the background) or "queue" (a direct action on the screen has to wait its turn)."""
    q = re.match(r"\W*(what|who|when|where|why|how|is|are|can|could|does|do|did|tell me|any)\b", text, re.I)
    if len(text.split()) >= 4 and not q and not DIRECT.search(text) and running < most:
        return "job"
    return "queue"


ANSWER_CALLS = re.compile(r"\b(?:(stop|don'?t|do not|no more)\W+(?:answering|answer|picking up|pick up)|(?:answer|pick up|take)\W+(?:all )?my (?:whatsapp )?calls?)\b(?:\W+my (?:whatsapp )?calls?)?", re.I)


class App:
    def __init__(self):
        self.state, self.ui, self.pending = "off", queue.Queue(), None
        self.in_call, self.call_stop = False, threading.Event()
        self.wa, self.phone_down = None, False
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
        self.bar, self.doing = LiveBar(self.root), ""
        self.captions.place(x, y, SIZE, sh)
        self.tick_n, self.moved, self.hidden, self.full = 0, False, False, False
        self.mouth = Mouth(self._spoken, GREETINGS + FILLERS)
        self.agent, self.ears = Agent(self), Ears(self)
        self.jobs, self.later = Jobs(self, self._worker), []
        self.panel, self.badge = jobspanel.Panel(self.root, self.jobs, lambda j: self.heard(f"show me {j.name}") if j.state != "waiting" else self.jobs.show(j)), jobspanel.Badge(self.root, lambda: self.panel.open())
        self.todo, self.turn = [], threading.Lock()  # tasks waiting for their turn
        self.mouth.hold = lambda: self.ears.talking
        self.last_words, self.learned = ("", 0.0), None  # the last request (to put a misheard word right), the word learned last
        self.remote = remote.Remote(self, self._cloud)
        self.agent.shared = shared.Shared(self.agent, self._cloud)
        self.agent.shared.start()
        self.mouth.say = self.remote.wrap(self.mouth.say, lambda t: self.show(t, "", 6), FILLERS)
        self.remote.start()
        self.sched = schedule.Schedule()
        threading.Thread(target=self._scheduler, daemon=True).start()
        self.ears.start()
        threading.Thread(target=hands.load_apps, daemon=True).start()
        threading.Thread(target=self._reminders, daemon=True).start()
        threading.Thread(target=self._phone, daemon=True).start()
        threading.Timer(30, self._resume_jobs).start()
        threading.Thread(target=self._calls_done, daemon=True).start()
        threading.Thread(target=self._watch_calls, daemon=True).start()
        threading.Thread(target=self._harvest_contacts, daemon=True).start()
        threading.Thread(target=self._watchdog, daemon=True).start()
        threading.Thread(target=self._keep_brain, daemon=True).start()
        self._tick()

    # ---- called from other threads ----
    def set_state(self, s):
        self.state = s

    def live(self, text):
        """Your words, as they are being read, for the bar above the orb."""
        self.ui.put(lambda: self.bar.set_words(text))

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

    def heard(self, text, woke=True, sure=True):
        self.remote.local()
        p = self.pending
        if p and p.get("options") and (choice := wasend.pick(text, p["options"])):
            p["pick"] = choice
            p["done"].set()
            return
        if p and p.get("edits") is not None and (change := wasend.edit(text, p["edits"])) and not (change[0] == "to" and yesno(text) and change[1].lower().split()[0] == p["name"].lower().split()[0]):
            p["edit"] = change  # "yes, send it to Rahul" about Rahul is a plain yes
            p["done"].set()
            return
        m = ANSWER_CALLS.search(text)
        if m:  # a standing setting, so only her own words change it
            SETTINGS["answer_calls"] = not m.group(1)
            save_settings()
            self.mouth.say("Okay. I'll pick up your WhatsApp calls after a few rings, take a message and tell you. Say stop answering my calls to turn it off." if not m.group(1) else "Okay, I won't answer your calls.")
            return
        if not p and (told := privacy.said(text, self._app_named)):  # "never look at my WhatsApp": a standing setting too
            if told[1] is not None:
                SETTINGS["private_apps"] = told[1]
                save_settings()
            self.mouth.stop()
            self.mouth.say(told[0])
            return
        if stops(text) or CANCEL.match(text):
            log_stop("sleep" if stops(text) else "cancel", text, busy=self.agent.busy, speaking=self.mouth.speaking, waiting=bool(self.pending), jobs=len(self.jobs.running()), woke=woke)
            if self.pending:
                self.pending["done"].set()
            self.mouth.stop()
            self.agent.stop()
            self.agent.extra.clear()
            self.todo.clear()
            self.agent.handed = False
            self.ui.put(self.captions.clear)
            if stops(text):
                self.ears.sleep()
                self.state = "idle"
                if not self.full:
                    self.note("Sleeping. Say “Hey Friday” or click me.", 3)
        elif LEARN_ME.search(text) and not self.agent.busy:
            self.mouth.stop()
            threading.Thread(target=self._learn, daemon=True).start()
        elif self.pending and yesno(text) is not None:
            self.pending["yes"] = yesno(text)
            self.pending["done"].set()
        elif self.pending and not self.pending.get("job") and len(text.split()) < 3:
            pass  # a stray word while a question waits
        elif self.pending and not self.pending.get("job"):  # a new request while a question waits: like other assistants, the question is dropped and the request goes on
            p = self.pending
            p["yes"] = False
            p["done"].set()

            def again():
                end = time.time() + 3
                while self.pending is p and time.time() < end:
                    time.sleep(0.05)
                self.heard(text, woke, sure)
            threading.Thread(target=again, daemon=True).start()
        elif not self.pending and (fixed := self._words(text)) is not None:
            self.mouth.stop()
            if fixed[0]:
                self.mouth.say(fixed[0])
            if fixed[1]:
                self.heard(fixed[1], woke, sure)
        elif not self.pending and (planned := self.sched.said(text)) is not None:  # "remind me tomorrow at 9 ...", "every morning at 8 ...", "cancel the gym reminder"
            if not self.agent.busy:
                self.mouth.stop()
            self.ui.put(self.captions.clear)
            self.agent.remember(text, planned)
            self.mouth.say(planned)
        elif not self.in_call and not self.pending and (picked := self._picked(text)):  # "send the selected text to my WhatsApp"
            self.mouth.stop()
            threading.Thread(target=self._send_picked, args=picked, daemon=True).start()
        elif not self.in_call and not self.pending and (to_send := wasend.parse(text)):  # "send Reyaansh a message saying ...": done by a ready-made routine, no model
            self.mouth.stop()
            threading.Thread(target=self._send_message, args=to_send, daemon=True).start()
        elif not self.in_call and (told := phonebook.parse_save(text)):  # "Reyaansh's number is 98765 43210"
            self.mouth.stop()
            threading.Thread(target=self._save_number, args=told, daemon=True).start()
        elif (about_job := self.jobs.said(text)) is not None:  # "show me", "hide it", "how's it going"
            self.mouth.stop()
            self.ui.put(self.captions.clear)
            if about_job:
                self.mouth.say(about_job)
        elif (sup := SUPERSEDE.match(text)) and len(sup.group(2).split()) >= 3 and (self.agent.busy or self.todo or self.jobs.running()):
            log_stop("supersede", text, busy=self.agent.busy)
            self.mouth.stop()  # the new request takes over from whatever is running
            self.agent.stop()
            self.agent.extra.clear()
            self.todo.clear()
            self.ui.put(self.captions.clear)

            def then():
                end = time.time() + 6
                while self.agent.busy and time.time() < end:
                    time.sleep(0.1)
                self.heard(sup.group(2).strip(), woke, sure)
            threading.Thread(target=then, daemon=True).start()
        elif START.search(text) and len(text.split()) > 4 and not self.agent.busy:
            self.mouth.stop()
            self.mouth.say(self.start_job(text))
        elif self._background(text):
            log.info("a task, so it runs in the background")
            self.mouth.stop()
            self.mouth.say(self.start_job(text))
        elif self.agent.busy:  # she is working on something: that goes on, and so does the conversation
            if ABOUT_IT.search(text):
                self.agent.extra.append(text)  # "no, the other one", "and also..."
                self.note(f"“{text[:60]}”")
            else:
                threading.Thread(target=self._meanwhile, args=(text, sure), daemon=True).start()
        else:
            self.mouth.stop()
            self.agent.busy = True
            self.state = "thinking"
            self.ui.put(self.captions.clear)  # also takes any old yes/no away
            self.note(f"“{text[:60]}”")
            threading.Thread(target=self._do, args=(text, sure), daemon=True).start()

    def _words(self, text):
        """Is this about a word she misheard? (what to say, the last request put right to do again), or None. Learns it for next time."""
        (before, at), now = self.last_words, time.time()
        if words.SHOW.match(text):
            rows = words.pairs()
            if rows:
                os.startfile(words.FILE)
            return (f"I've learned {len(rows)}: " + ", ".join(f"{a} is {b}" for a, b in rows[-5:]) + ". They're open on the laptop, delete any line you don't want." if rows else "None yet. When I mishear something, say: no, I said, and then the right words."), ""
        if m := words.FORGET.match(text):
            return ("Forgotten." if words.remove(m["word"]) else "I hadn't learned that one."), ""
        if self.learned and now - self.learned[1] < 120 and words.UNDO.match(text):
            words.remove(self.learned[0])
            self.learned = None
            return "Forgotten.", ""
        if (m := words.WHEN.match(text)) and words.close(m["wrong"], m["right"]) >= 0.55 and words.add(m["wrong"], m["right"]):  # it sounds alike: a mishearing. Otherwise it's a nickname, for her notes
            self.learned = (words._bare(m["wrong"]), now)
            return f"Okay. {m['wrong']} is {m['right']}.", ""
        if (m := words.FIX.match(text)) and before and now - at < 90 and (got := words.misheard(before, m["right"], m["wrong"])):
            self.last_words = (got[1], now)
            if words.add(got[0], m["right"]):
                self.learned = (got[0], now)
            return "", got[1]
        if len(text.split()) > 1:
            self.last_words = (text, now)
        return None

    def _background(self, text):
        """A request that is a piece of work, not a direct action on what's on screen: it goes to a background job by default."""
        if len(text.split()) < 5 or not TASK_WORDS.search(text) or DIRECT.search(text) or self.agent.handed or len(self.jobs.running()) >= self.jobs.MOST:
            return False
        try:
            return not quick.steps(text) and not self.agent.memory.replay_for(text) and not self.agent._just_talk(text)
        except Exception:  # noqa: BLE001
            return False

    def prefetch(self, text):
        """A head start for the model while the sentence is being confirmed. Never for a command that needs no model, a yes/no, a stop or a waiting question."""
        if self.pending or self.agent.busy or self.agent.handed or stops(text) or CANCEL.match(text) or yesno(text) is not None or len(text.split()) < 3:
            return
        try:
            if quick.steps(text) or self.agent.memory.replay_for(text):
                return
        except Exception:
            return
        self.agent.prefetch(text)

    def start_call(self, name, purpose):
        """Pookie asked for a call. Asks for a spoken yes with the name said back; then Friday calls and talks (call.py), and Pookie hears a summary."""
        if self.in_call:
            return "I'm already on a call."
        if phonebook.ready(self._cloud):  # real phone calls are set up: they replace the WhatsApp ones
            threading.Thread(target=self._phone_call, args=(name, purpose), daemon=True).start()
            return "Checking the number with Pookie. Say nothing more."
        threading.Thread(target=self._call, args=(name, purpose), daemon=True).start()
        return "Asking Pookie to confirm the call. Say nothing more."

    def start_message(self, name, message):
        """The model asked to send a WhatsApp message (for a request the plain parser did not understand). Same careful routine."""
        if self.in_call:
            return "I'm on a call, so I didn't send it."
        same, now = (name.lower().strip(), " ".join(re.findall(r"\w+", message.lower()))), time.time()
        if self._asked[0] == same and now - self._asked[1] < 60:  # the model sometimes asks for the same message twice in one go (23 Dec)
            return "Already asking Pookie about this message. Say nothing more."
        self._asked = (same, now)
        threading.Thread(target=self._send_message, args=(name, message), daemon=True).start()
        return "Asking Pookie to confirm the message. Say nothing more."

    @staticmethod
    def _app_named(name):
        """The real name of an app or site Pookie means, or None."""
        try:
            app = hands.find_app(name, exact=True)
            if not app and len(name) > 3:  # "Teams" is "Microsoft Teams": one app with this whole word in its name, never a guess between two
                fits = [a for a in hands.load_apps() if re.search(rf"\b{re.escape(name)}\b", a, re.I)]
                app = fits[0] if len(fits) == 1 else None
        except Exception:  # noqa: BLE001
            app = None
        return app if app and len(name) > 3 else name.title().replace("Youtube", "YouTube").replace("Linkedin", "LinkedIn") if name.lower() in quick.SITES and len(name) > 1 else None

    def _picked(self, text):
        import listen
        return wasend.picked(text, listen.contacts())

    def _send_picked(self, where, name):
        """Send the text Pookie selected or copied. Taken once, read back, and it goes out only after a yes, like every message."""
        while self.agent.busy or self.mouth.speaking:
            time.sleep(0.2)
        try:
            text = wasend.tidy(hands.copied() if where == "copied" else hands.selection())
        except hands.Blocked:
            return self.mouth.say("I stay out of that window, so I can't take the text myself. Press Control C, then say: send what I copied to my WhatsApp.")
        except Exception as e:  # noqa: BLE001
            log.info("taking the %s text failed: %s", where, type(e).__name__)
            return self.mouth.say("I couldn't read that text. Press Control C, then say: send what I copied to my WhatsApp.")
        if not text:
            return self.mouth.say("There's no text on the clipboard." if where == "copied" else "Nothing is selected in that window. Select the text and ask me again.")
        if len(text) > 3000:  # typing stops there, and half a message must never go out
            return self.mouth.say("That's too long for me to type into WhatsApp. Paste it yourself, or pick a shorter part.")
        self._send_message(name, text)

    _one_message, _asked = threading.Lock(), (None, 0.0)

    def _send_message(self, name, message):
        """One message at a time: with two questions open at once, a yes could land on the wrong one."""
        with self._one_message:
            self._send_one(name, message)

    def _send_one(self, name, message):
        """Read the message back, send it only after Pookie's spoken yes, and say what really happened."""
        import listen
        import whatsapp
        while self.agent.busy or self.mouth.speaking:
            time.sleep(0.2)
        people, chosen, result = listen.contacts(), False, "Okay, I left it. Nothing was sent."

        def person(n):
            return listen.fix_people(f"message {n}").removeprefix("message ").strip() or n  # her contacts' spelling

        def which(options, who):
            """Which of them? None if that stays unclear."""
            options = options[:4]
            return self._question(f"Which {who.split()[0]}: {', '.join(options[:-1])} or {options[-1]}?", options=options).get("pick")
        mine = None
        if name.lower().strip() in ("you", "me", "myself"):  # Pookie's own chat
            mine = whatsapp.my_chat()
            if not mine:
                self.mouth.say("I haven't seen your own chat in WhatsApp yet. Open it once, then ask me again.")
                return self._next()
        name, chosen = mine or person(name), bool(mine)
        for _ in range(8):  # every change is read back and needs its own yes
            if hands.CODE.search(message) or hands.SECRET_FIELD.search(message):
                result = "I don't send codes, passwords or card details in messages. That one is yours to send."
                break
            fits = wasend.called(name, people)
            if not chosen and len(fits) > 1:
                name = which(fits, name)
                chosen = True
                if not name:
                    result = "I wasn't sure who, so I didn't send it."
                    break
            elif not chosen and fits:
                name = fits[0]
            p = self._question(f"Send this to {'your own chat' if name == mine else name} on WhatsApp: {wasend.aloud(message)}. Say yes to send.", edits=people, name=name)
            if p.get("edit"):
                what, new = p["edit"]
                if what == "change":
                    message = new
                elif what == "add":
                    message = message.rstrip() + ("" if message.rstrip()[-1:] in ".!?," else ".") + " " + new[0].upper() + new[1:]
                elif what == "to":
                    name, chosen = person(new), False
                else:
                    rest = [c for c in wasend.called(name.split()[0], people) if c != name]
                    other = rest[0] if len(rest) == 1 else which(rest, name) if rest else None
                    if not other:
                        result = f"I don't know another {name.split()[0]}. Say it again with the full name. Nothing was sent."
                        break
                    name, chosen = other, True
                continue
            if not p["yes"]:
                result = "Okay, I didn't send it." if p["answered"] else "I didn't hear a yes, so I didn't send it."
                break
            while True:  # the screen is hers alone until it is sent: another request waits its turn instead of clicking in between
                with self.turn:
                    if not self.agent.busy:
                        self.agent.busy = True
                        break
                time.sleep(0.1)
            self.agent.stop_flag = False
            wa = whatsapp.WhatsApp(self.confirm, stopped=lambda: self.agent.stop_flag)
            several = None
            try:
                hands.begin("send a WhatsApp message")
                result = wa.send(name, message)
            except whatsapp.Several as e:
                several = e.names
            except Exception as e:  # noqa: BLE001
                log.info("whatsapp send failed at stage %s: %s (%s)", wa.stage or "?", type(e).__name__, hands.why(str(e)))
                result = str(e)[:160] if isinstance(e, (ValueError, hands.Unsure, hands.Blocked)) else "I couldn't send it. WhatsApp didn't answer the way I expected."
            finally:
                hands.finish()
                self.agent.busy = False
            if several:  # nothing was typed yet: choose, then the new name is read back for its own yes
                name = which(several, name)
                chosen = True
                if name:
                    continue
                result = "I wasn't sure who, so I didn't send it."
            log.info("whatsapp message: %s", "sent" if result.startswith("Sent") else "not confirmed")
            break
        self.mouth.say(result.replace(mine, "your own chat") if mine else result)
        self._next()

    def _save_number(self, name, number):
        while self.agent.busy or self.mouth.speaking:
            time.sleep(0.2)
        if self.confirm(f"Save {phonebook.spoken(number)} for {name}?"):
            phonebook.save(name, number)
            self.mouth.say(f"Saved. Say call {name.split()[0]} about something, and I'll ask you first.")
        else:
            self.mouth.say("Okay, I didn't save it.")

    def _phone_call(self, name, purpose):
        """A real phone call: only to a number Pookie saved, and only after a spoken yes with the number read back."""
        while self.agent.busy or self.mouth.speaking:
            time.sleep(0.2)
        entry = phonebook.lookup(name)
        if not entry:
            self.mouth.say(f"I don't have a number for {name}. Tell me, like: {name.split()[0]}'s number is, and then the digits.")
            return
        why = purpose.strip() or "a quick hello"
        if not self.confirm(f"Call {entry['name']} on {phonebook.spoken(entry['number'])} about {why}? I'll say I'm your AI assistant."):
            self.mouth.say("Okay, I won't call.")
            return
        log.info("phone call requested")
        self.mouth.say(phonebook.dial(self._cloud, entry["name"], entry["number"], why))

    def _call(self, name, purpose, incoming=False):
        import call as callmod
        import listen
        import loopback
        import whatsapp
        if not incoming:
            while self.agent.busy or self.mouth.speaking:
                time.sleep(0.2)
            why = purpose.strip() or "a quick hello"
            if not self.confirm(f"Call {name} on WhatsApp about {why}? I'll tell them I'm your AI assistant."):
                self.mouth.say("Okay, I won't call.")
                return
        self.in_call, self.ears.open = True, False
        self.call_stop.clear()
        source = None
        try:
            source = loopback.Both()
            if source.error:
                raise RuntimeError("I couldn't listen to the call sound: " + source.error)
            threading.Thread(target=self._esc_ends_call, daemon=True).start()
            self.note(f"{'Answering a call from' if incoming else 'On a call with'} {name}. Esc or click me to end it.", 600)
            c = callmod.Call(source=source, speak=self._say_on_call, speaking=lambda: self.mouth.speaking, vad=listen.Vad(), hear=self.ears.hear, stop=self.call_stop,
                             think=lambda msgs: (self.agent._llm(msgs, tools=False).get("content") or ""), driver=self.wa if incoming else whatsapp.WhatsApp(self.confirm), caller=name if incoming else "",
                             max_secs=240 if incoming else 420, idle_secs=20 if incoming else 30)
            summary = c.answer() if incoming else c.run(name, purpose)
            log.info("call: stage=%s, ended=%s, they spoke %d times, I spoke %d times, call sound peaks %s", getattr(c.driver, "stage", ""), c.ended or "?", sum(w == "them" for w, _ in c.talk), sum(w == "me" for w, _ in c.talk), source.peaks())
        except Exception as e:  # noqa: BLE001
            log.exception("call failed")
            summary = f"The call didn't work: {str(e)[:120]}"
        finally:
            self.call_stop.set()
            if source:
                source.close()
            self.in_call = False
            try:
                import sound
                time.sleep(1.5)
                sound.restore_own_volume()  # Windows turns other sounds down during a call and may not give them back
            except Exception:  # noqa: BLE001
                pass
        self.mouth.stop()
        self.note(summary[:200], 30)
        self.mouth.say(summary)
        log.info("call finished")

    def _say_on_call(self, text):
        """Friday's voice on a call: first make sure Windows hasn't turned her down."""
        try:
            import sound
            sound.restore_own_volume()
        except Exception:  # noqa: BLE001
            pass
        self.mouth.say(text)

    def _watch_calls(self):
        """With "answer my calls" on, and the laptop otherwise free, an incoming WhatsApp call is picked up after a few rings and Friday takes a message.
        A ring is heard first (WhatsApp's own sound, read from Windows), then the Accept button is looked for: no guessing at a window that may not exist.
        Off unless Pookie said so; "stop answering my calls" turns it off again."""
        import sound
        import whatsapp
        self.wa = whatsapp.WhatsApp(self.confirm)
        beats, began, told, tick = [], 0.0, False, 0
        while True:
            time.sleep(0.8)
            tick += 1
            if tick % (2 if self.in_call else 25) == 1:  # every ~20 s (every 1.6 s on a call): Windows turns Friday down while a call is on the speakers, even to 0
                n = sound.restore_own_volume()
                if n:
                    log.info("Friday's own volume had been turned down by Windows; back to full")
            if not SETTINGS.get("answer_calls") or self.in_call or self.pending or self.full:
                beats, began, told = [], 0.0, False
                continue
            try:
                heard = sound.heard(0.4) or {}
            except Exception:  # noqa: BLE001
                continue
            beats = (beats + [any(k.startswith("whatsapp") and v > 0.01 for k, v in heard.items())])[-6:]
            if sum(beats) < 3 and not began:
                continue
            if not began:
                began = time.time()
                log.info("WhatsApp is making a ringing sound")
            if not any(beats):  # the sound stopped: answered elsewhere or the caller gave up
                beats, began, told = [], 0.0, False
                continue
            try:
                who = self.wa.incoming()
            except Exception:  # noqa: BLE001
                who = None
            if who and time.time() - began >= 5:  # a few rings, in case Pookie picks up themselves
                beats, began, told = [], 0.0, False
                log.info("answering the call for Pookie")
                self._call(who, "", incoming=True)
            elif not who and not told and time.time() - began > 6:
                told = True
                log.info("ringing, but no Accept button found; windows: %s; buttons: %s", self.wa.windows_seen(), self.wa.labels())

    def _keep_brain(self):
        """FreeLLMAPI (Friday's models) is started if it isn't running and checked every 30 seconds; down or stuck, it is started again (minimised)."""
        import brain
        base = ENV.get("FREELLM_URL", "http://localhost:31415")
        exe = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "freellmapi-desktop", "FreeLLMAPI.exe")
        if not ("localhost" in base or "127.0.0.1" in base) or not os.path.exists(exe):
            return
        url, key = base.replace("localhost", "127.0.0.1").rstrip("/") + "/v1/models", ENV.get("FREELLM_KEY", "")

        def probe():
            try:
                return httpx.get(url, headers={"Authorization": f"Bearer {key}"}, timeout=3).status_code < 500
            except httpx.HTTPError:
                return False

        def running():
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq FreeLLMAPI.exe", "/NH"], capture_output=True, text=True, creationflags=0x08000000).stdout
            return "FreeLLMAPI.exe" in out

        def launch():
            info = subprocess.STARTUPINFO()
            info.dwFlags, info.wShowWindow = 1, 7  # minimised, without taking focus
            subprocess.Popen([exe], startupinfo=info, close_fds=True)

        def kill():
            subprocess.run(["taskkill", "/F", "/IM", "FreeLLMAPI.exe"], capture_output=True, creationflags=0x08000000)
            time.sleep(2)

        b = brain.Brain(probe, running, launch, kill, log=log.info)
        while True:
            try:
                b.check()
            except Exception:  # noqa: BLE001
                log.exception("brain check failed")
            time.sleep(30)

    def _watchdog(self):
        """Every 10 seconds: is the listening loop alive? If it has stopped or gone quiet for over 10 s, a fresh one takes over."""
        time.sleep(40)
        while True:
            time.sleep(10)
            if self.in_call or not SETTINGS.get("listening") or not self.ears.started:
                continue
            age = time.time() - self.ears.beat
            if needs_restart(age, self.ears.runner.is_alive()):
                log.info("watchdog: the listening loop was %s for %d s; restarted it", "dead" if not self.ears.runner.is_alive() else "stuck", age)
                log_stop("watchdog", "", loop_age=int(age), busy=self.agent.busy, speaking=self.mouth.speaking)
                self.ears.restart()
                self.ui.put(lambda: self.captions.status("My ears stalled, so I restarted them.", 6))

    def _harvest_contacts(self):
        """Names from her own WhatsApp chat list (what is on screen), kept on this PC, so "Rianch" can be heard as Reyaansh. Reads only; every 15 minutes."""
        import listen
        time.sleep(30)
        while True:
            try:
                rows = []
                for hwnd, _t, exe in hands.windows():
                    if exe.startswith("whatsapp") and not ctypes.windll.user32.IsIconic(hwnd):
                        rows += [e["name"] for e in hands._scan(hwnd) if e["kind"] == "dataitem"]
                n = listen.remember_contacts(listen.names_in(rows))
                if n:
                    log.info("learned %d names from the chat list", n)
            except Exception:  # noqa: BLE001
                pass
            time.sleep(900)

    def _esc_ends_call(self):
        while self.in_call:
            if ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000:
                self.call_stop.set()
                return
            time.sleep(0.1)

    def _meanwhile(self, text, sure):
        """Said while a task runs: talk is answered at once, another task waits for its turn."""
        answer = self.agent.aside(text)
        if answer is None and route_busy(text, len(self.jobs.running()), self.jobs.MOST) == "job" and not self.pending and not quick.steps(text):
            log.info("a second task, so it runs alongside the first")  # two things at once: this one goes to the background
            self.mouth.say(self.start_job(text))
        elif answer is None:
            self.todo.append((text, sure))
            log.info("another task is waiting (%d)", len(self.todo))
            self.mouth.say(random.choice(("Okay, that's next.", "Got it, right after this.", "Sure, next.")))
            if not self.agent.busy:
                self._next()
        elif answer and "not for me" not in answer.lower():
            self.mouth.say(answer)

    def _next(self):
        with self.turn:
            if self.agent.busy or not self.todo:
                return
            text, sure = self.todo.pop(0)
            self.agent.busy = True
        self._do(text, sure)

    def _do(self, text, sure=True):
        try:
            self._one(text, sure)
        finally:
            self.agent.busy = False
        self._next()

    def _one(self, text, sure=True):
        plan = None if self.pending or self.agent.handed else quick.steps(text)
        replayed = False
        if not plan and not self.pending and not self.agent.handed:
            plan = self.agent.replay_plan(text)  # done this exact thing before: the same steps again, no model
            replayed = bool(plan)
        if not plan:
            return self.agent.run(text, sure=sure)
        began, did, last = time.time(), [], ""
        self.agent.stop_flag = False
        waiting = threading.Timer(1.8, self.filler)  # finding a song takes a few seconds: never a silence
        waiting.start()
        try:
            hands.begin(text)
            for n, (say, act, opens) in enumerate(plan):
                if self.agent.stop_flag:
                    return
                if say and (len(plan) == 1 or not act):
                    self.mouth.say(say)
                if act:
                    load = time.time() + (5 if n and plan[n - 1][2] else 0)
                    try:
                        while True:
                            try:
                                out = act()
                                break
                            except hands.Unsure:  # the page that was just opened may still be loading
                                if time.time() > load:
                                    raise
                                time.sleep(0.2)
                                hands.adopt(True)
                    except hands.NeedsYes as q:
                        if not self.confirm(str(q)):
                            self.mouth.say("Okay, left it.")
                            return
                        out = act(yes=True)
                    last = out if isinstance(out, str) else str(out or "")
                    if n < len(plan) - 1:
                        hands.adopt(opens)
                        hands.settle()
                        hands.adopt(opens)
                did.append(last or say)
            waiting.cancel()
            if isinstance(last, quick.music.Said):  # what really happened, checked
                self.mouth.say(last)
            elif not plan[-1][0]:
                self.mouth.say(random.choice(("Done.", "There.", "Okay, done.", "Yep, done.")))
            log.info("quick command took %.1f s", time.time() - began)
        except hands.Unsure:  # no single clear match: the model looks at the screen
            hands.finish()
            if replayed:
                self.agent.memory.drop_replay(text)
            log.info("quick command handed on after %.1f s", time.time() - began)
            done, did = did, []  # the agent remembers the whole request itself
            self.agent.run(text, done)
        except Exception as e:
            log.info("quick command failed: %s", type(e).__name__)
            if replayed and not isinstance(e, (hands.Blocked, hands.Busy, hands.NeedsYes)):  # the screen has changed since: forget the shortcut, let the model do it
                self.agent.memory.drop_replay(text)
                hands.finish()
                did = []
                self.agent.run(text, sure=sure)
                return
            self.mouth.say(str(e)[:150] if isinstance(e, (hands.Blocked, ValueError)) else "You're using the mouse, so I stopped." if isinstance(e, hands.Busy)
                           else "That didn't work, Pookie.")
        finally:
            waiting.cancel()
            hands.finish()
            self.agent.busy = False
            if did:
                self.agent.remember(text, " ".join(did) or "Done.")
            self.note("", 2)

    def step(self, label):
        self.state = "working"
        self.doing = label
        self.note(label)

    def answer(self, text, spoken=False):
        if self.agent.stop_flag:  # told to stop: be quiet about it
            return
        self.note("", 2)
        if not spoken:  # (a streamed answer was already said sentence by sentence)
            self.mouth.say(text)
        self.ears.barge.keep()

    def ack(self):
        """An instant "On it" for a request that takes a moment."""
        if time.time() - getattr(self, "filled", 0) > 5 and not self.mouth.speaking:
            self.filled = time.time()
            self.mouth.say(random.choice(("On it.", "On it, Pookie.", "Sure, on it.")))

    # ---- background jobs ----
    def _worker(self, job, jobs):
        a = Agent(_JobApp(job, jobs), job)
        a.memory = self.agent.memory
        return a

    def start_job(self, goal):
        problem = self.jobs.start(goal)
        if not problem:
            self.agent.remember(goal, "(started as a background job)")
            log.info("job started")
        return problem or random.choice(("On it. Say show me whenever you want to look.", "I'll get on with it quietly. Say show me when you want to see.", "Leave it with me."))

    def _notice(self, text, secs=10):
        """A quiet line beside the orb; during a film it waits until the film is over."""
        if self.full:
            self.later.append(text)
        else:
            self.note(text, secs)

    def open_jobs(self):
        self.ui.put(self.panel.open)
        n = len(self.jobs.running())
        return f"Here are your jobs. {n} running." if n else "Here are your jobs."

    def _resume_jobs(self):
        """After a restart: unfinished jobs carry on from their saved plan, and she says which."""
        try:
            names = self.jobs.resume_unfinished()
        except Exception:
            log.exception("resuming jobs failed")
            return
        if names:
            log.info("resumed %d unfinished job(s)", len(names))
            say = "I picked " + (f"{len(names)} unfinished jobs" if len(names) > 1 else "an unfinished job") + " back up after the restart: " + "; ".join(n[:40] for n in names) + "."
            self._notice(say, 12)
            self._when_free(lambda: self.mouth.say(say))

    def _when_free(self, speak, limit=600):
        """Say something later, when Pookie isn't mid-sentence, on a call, or in the middle of a question."""
        def run():
            end = time.time() + limit
            while time.time() < end and (self.in_call or self.pending or self.agent.busy or self.mouth.speaking or self.full or time.time() - self.ears.voice_at < 1.5 and self.ears.open):
                time.sleep(0.5)
            speak()
        threading.Thread(target=run, daemon=True).start()

    def job_done(self, job):
        self.agent.history = (self.agent.history + [{"role": "assistant", "content": f"(Background job finished: {job.name})\n{job.result[:2500]}"}])[-12:]
        self._notice("Finished. Say “show me”." if job.state == "done" else "Got stuck on that job. Say “show me”.")
        ok = job.state == "done"
        jobspanel.toast("Friday: job finished" if ok else "Friday: job got stuck", job.name[:80] + (f" ({len(job.unfinished)} part(s) not finished)" if ok and job.unfinished else ""))
        extra = f" {len(job.unfinished)} part{'s' if len(job.unfinished) > 1 else ''} not finished, it's in the page." if ok and job.unfinished else ""
        self._when_free(lambda: self.mouth.say((f"Pookie, {job.name[:50]} is done." if ok else f"Pookie, {job.name[:50]} got stuck.") + extra))
        self.remote.add(job.result)
        if job.phone:
            self._say_phone((("Done, Pookie.\n" if job.state == "done" else "Got stuck, Pookie.\n") + job.result)[:1400])

    def _cloud(self, path, body=None, timeout=15):
        """The online copy (where WhatsApp lands). Same passcode; only this laptop's orb says it's a job."""
        base = (ENV.get("FRIDAY_URL") or "").rstrip("/")
        if not base.startswith("https://"):
            return None
        r = httpx.post(base + path, json=body or {}, timeout=timeout, headers={"x-friday-passcode": ENV.get("FRIDAY_PASSCODE", ""), "x-friday-job": "1"})
        return r.json() if r.status_code == 200 else None

    def _phone(self):
        """Tasks Pookie texted from her phone ("pc open my downloads") start as background jobs; the result goes back to her WhatsApp."""
        while True:
            time.sleep(15)
            if not remote.on():
                continue
            try:
                got = self._cloud("/api/pc/take")
            except (httpx.HTTPError, ValueError) as e:
                if not self.phone_down:
                    log.info("phone tasks: can't reach the online copy (%s)", type(e).__name__)
                self.phone_down = True
                continue
            if got is None and not self.phone_down:
                log.info("phone tasks: the online copy said no (check FRIDAY_URL and the passcode)")
            self.phone_down = got is None
            for task in (got or {}).get("tasks", [])[:2]:
                log.info("a task came from the phone")
                problem = self.start_job(task)
                self.ui.put(lambda t=task: self.note("From your phone: " + t[:60], 8))
                if self.jobs.all and not self.jobs.all[-1].phone and self.jobs.all[-1].goal == task:
                    self.jobs.all[-1].phone = True
                if problem and "already" in problem:
                    self._say_phone("I'm busy with two jobs on the laptop, Pookie. Send it again in a bit.")

    def _calls_done(self):
        """Finished phone calls wait on the online copy: save each as a note in Documents\\Friday Calls and say the gist. (Her WhatsApp summary was already sent.)"""
        while True:
            time.sleep(60)
            if self.in_call or not (ENV.get("FRIDAY_URL") or "").startswith("https://"):
                continue
            try:
                got = self._cloud("/api/phone/take", {})
            except (httpx.HTTPError, ValueError):
                continue
            for rec in (got or {}).get("calls", [])[:10]:
                try:
                    path = phonebook.save_record(rec)
                    log.info("phone call saved: %s", path)
                except OSError:
                    log.exception("couldn't save the call note")
                who = rec.get("name") or rec.get("from") or "someone"
                gist = (rec.get("summary") or "")[:220]
                self._notice(f"Call with {who} is over. Notes saved.", 12)
                self._when_free(lambda w=who, g=gist, m=rec.get("mode"): self.mouth.say(f"Pookie, your call with {w} is over. {g}" if m == "out" else f"Pookie, {w} left a message. {g}"))

    def _say_phone(self, text):
        try:
            self._cloud("/api/pc/say", {"text": text})
        except (httpx.HTTPError, ValueError):
            log.info("couldn't text the phone")

    # ---- reminders and routines ----
    def add_schedule(self, a):
        """The model understood a harder phrase: checked here, and only what is really saved is confirmed."""
        import datetime as dt
        what, now = " ".join(str(a.get("what", "")).split())[:300], dt.datetime.now()
        try:
            at = dt.datetime.fromisoformat(str(a.get("when", "")).strip()[:19].replace("Z", ""))
        except ValueError:
            return "That failed: when must look like 2026-12-23T09:00."
        rep = {"hourly": {"mins": 60}, "daily": {"days": list(range(7)), "h": at.hour, "m": at.minute}, "weekdays": {"days": [0, 1, 2, 3, 4], "h": at.hour, "m": at.minute},
               "weekly": {"days": [at.weekday()], "h": at.hour, "m": at.minute}}.get(str(a.get("repeat", "no")))
        if len(what) < 2 or hands.TOLD.search(what):
            return "That failed: say what it is about."
        if at <= now:
            if not rep:
                return f"That failed: {at:%d %B %H:%M} is already over (now it is {now:%d %B %H:%M})."
            at = schedule.after(rep, now)
        return self.sched.add("do" if a.get("kind") == "do" else "remind", what, at, rep)

    def my_day(self):
        left = self.sched.today()
        return ("Your reminders today: " + ", ".join(f"{i['what']} at {schedule.clock(i['at'])}" for i in left[:5]) + ".") if left else ""

    def _scheduler(self):
        time.sleep(20)  # her ears and voice first
        while True:
            try:
                for item, late in self.sched.due():
                    self._its_time(item, late)
            except Exception:  # noqa: BLE001
                log.exception("the schedule failed")
            time.sleep(3)

    def _its_time(self, item, late):
        what, missed = item["what"], late > 180
        log.info("schedule: %s%s", item["kind"], f", {late / 60:.0f} min late" if missed else "")
        if item["kind"] == "remind":
            line = f"While I was off, you had a reminder: {what}." if missed else f"Pookie, reminder: {what}."
            self.sched.fired, self.sched.fired_at = what, self.sched.now()
            jobspanel.toast("Friday: reminder", what[:120])
            self._notice("Reminder: " + what, 60)
            self._when_free(lambda: self.mouth.say(line))
            if hands.away() > 300 and remote.on():
                threading.Thread(target=self._say_phone, args=("⏰ " + line,), daemon=True).start()
        elif late > 2 * 3600:
            self._when_free(lambda: self.mouth.say(f"I was off when this was due, so I skipped it: {what}."))
        else:
            self._when_free(lambda: self._perform(what), limit=1800)

    def _perform(self, what):
        """Do a planned thing now, the same way as if Pookie had just said it. It brings no yes with it: whatever goes out to somebody is asked first."""
        if hands.TOLD.search(what):
            return
        self.note("Planned: " + what[:60], 8)
        if to_send := wasend.parse(what):
            return self._send_message(*to_send)
        if DAY.match(what) or quick.steps(what) or ACCOUNTS.search(what) or self.agent._just_talk(what):
            with self.turn:
                if self.agent.busy:
                    return self.todo.append((what, True))
                self.agent.busy = True
            return self._do(what)
        problem = self.start_job(what)
        if problem and "already on" in problem:
            self.mouth.say(problem)

    def _reminders(self):
        """Reminders wait in the server's file until the orb is there to say them."""
        while True:
            time.sleep(20)
            if self.full or self.pending or self.agent.busy or self.mouth.speaking:
                continue
            try:
                r = httpx.post(f"http://127.0.0.1:{ENV.get('PORT') or 4321}/api/due", timeout=10, headers={"x-friday-passcode": ENV.get("FRIDAY_PASSCODE", ""), "x-friday-job": "1"})
                due = r.json().get("due", []) if r.status_code == 200 else []
            except (httpx.HTTPError, ValueError):
                continue
            if due:
                self.note("Reminder: " + " / ".join(due), 60)
                self.mouth.say("Reminder, Pookie. " + ". ".join(due))

    def job_asks(self, job):
        """A step that goes out to someone needs Pookie's yes. No answer means the job simply waits."""
        def run():
            if job.phone:
                self._say_phone(f"Needs your yes, Pookie, at the laptop or on my Laptop page: {job.question}")
            end = time.time() + 600
            while (self.pending or self.agent.busy or self.mouth.speaking or self.full) and time.time() < end:
                time.sleep(0.3)
            if not job.question or self.pending or self.full:
                return
            p = self.pending = {"done": threading.Event(), "yes": None, "job": job, "q": f"{job.name[:60]}: {job.question}", "id": remote.job_qid(job)}
            if self.ears.open:
                self.mouth.say(f"About that job. {job.question}")
            else:
                self.show(f"About that job. {job.question}", "say yes or no", 30)
            self.ui.put(lambda: setattr(self.captions, "ask", True))
            p["done"].wait(30)
            self.pending = None
            self.ui.put(self.captions.clear)
            if p["yes"] is not None:
                self.jobs.answer(job, p["yes"])

        threading.Thread(target=run, daemon=True).start()

    def quiet(self):
        """That wasn't meant for her: no words, no voice."""
        self.ui.put(self.captions.clear)

    def copy(self, text):
        self.ui.put(lambda: (self.root.clipboard_clear(), self.root.clipboard_append(text)))

    def filler(self):
        if time.time() - getattr(self, "filled", 0) > 5 and not self.mouth.speaking:
            self.filled = time.time()
            self.mouth.say(random.choice(FILLERS))

    def confirm(self, question):
        return self._question(question)["yes"]

    def _question(self, question, edits=None, options=None, name=""):
        """Ask out loud and wait. No answer: asked once more, and silence is never a yes. edits (her contacts): the message in the question may be changed instead.
        options: names to choose from. The answer: yes, answered, edit, pick."""
        p = self.pending = {"done": threading.Event(), "yes": False, "q": question, "id": f"q{time.time_ns()}", "edits": edits, "options": options, "name": name}
        self.mouth.say(question)
        self.ui.put(lambda: setattr(self.captions, "ask", not options))
        self.note("say which one" if options else "yes, no, or say what to change" if edits is not None else "say yes or no", 60)
        self.state = "awake"
        p["answered"] = self._answered(p, 20)
        if not p["answered"] and not question.startswith("Pookie, is that you"):
            self.mouth.say("I didn't hear which one. Say the name." if options else "I didn't hear an answer. Yes or no?")
            p["answered"] = self._answered(p, 15)
        self.pending = None
        self.ui.put(lambda: (self.captions.clear(), self.captions.status("Okay", 30)))
        log.info("confirmation: %s", "no answer" if not p["answered"] else "changed" if p.get("edit") or p.get("pick") else "yes" if p["yes"] else "no")
        return p

    def _answered(self, p, secs):
        """The clock starts when she has finished the question: a long message used to eat the time for the answer."""
        began = last = time.time()
        while not p["done"].wait(0.1):
            now = time.time()
            if self.mouth.speaking and now - began < 90:
                last = now
            elif now - last > (120 if self.remote.quiet() else secs):  # on the phone it takes longer to see it
                return False
        return True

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
        elif self.in_call:  # a click on the orb ends the call
            log_stop("click", "", what="ended the call")
            self.call_stop.set()
        elif self.ears.open or self.ears.listen_now or self.agent.busy or self.mouth.speaking:  # awake: a click sends her to sleep
            log_stop("click", "", what="sent her to sleep", busy=self.agent.busy, speaking=self.mouth.speaking)
            self.heard("go to sleep")
        else:
            self.ears.listen_now = True
            self.captions.type_here()

    def _menu(self, e):
        m, on = tk.Menu(self.root, tearoff=0), SETTINGS["listening"]
        if self.ears.open:
            m.add_command(label="End conversation", command=lambda: self.heard("go to sleep"))
        m.add_command(label="Turn microphone off" if on else "Turn microphone on", command=self._mic)
        m.add_command(label="Learn my voice again" if voice_id.active() else "Learn my voice (only obey me)",
                      command=lambda: threading.Thread(target=self._learn, daemon=True).start())
        if voice_id.active():
            m.add_command(label="Forget my voice", command=voice_id.forget)
        m.add_command(label="Forget what you learned", command=self.agent.memory.forget)
        m.add_command(label="Turn phone access off" if remote.on() else "Turn phone access on", command=self._phone_access)
        m.add_command(label="Stop sharing chats with my phone" if shared.on() else "Share chats with my phone", command=self._share)
        m.add_command(label="Words I learned", command=lambda: self.heard("show the words you learned"))
        m.add_command(label="Show my jobs", command=lambda: self.ui.put(self.panel.open))
        if self.jobs.all:
            m.add_command(label="Show me your work", command=lambda: self.heard("show me"))
        if self.jobs.running():
            m.add_command(label="Drop the background work", command=lambda: self.heard("drop the job"))
        m.add_command(label="Sign in to sites for background work", command=lambda: threading.Thread(target=self.agent.web.sign_in, daemon=True).start())
        m.add_separator()
        m.add_command(label="Close Friday", command=self.root.destroy)
        m.tk_popup(e.x_root, e.y_root)

    def _share(self):
        SETTINGS["shared_memory"] = not shared.on()
        save_settings()
        self.agent.shared.go.set()
        self.show("One chat everywhere" if shared.on() else "Chats stay on this laptop", "the web page and WhatsApp know what we said here" if shared.on() else "nothing new is sent to the online copy", 4)

    def _phone_access(self):
        SETTINGS["phone_access"] = not remote.on()
        save_settings()
        self.show("Phone access on" if remote.on() else "Phone access off", "your phone can use me on this laptop" if remote.on() else "nothing from your phone reaches this laptop", 4)

    def _mic(self):
        on = SETTINGS["listening"] = not SETTINGS["listening"]
        save_settings()
        self.show("Microphone on" if on else "Microphone off", "say “Hey Friday”" if on else "click me when you want to talk", 3)

    def _learn(self):
        if not voice_id.ensure_model() or self.ears.model is None:
            return self.show("I'm not ready to learn your voice yet.", "try again in a minute", 6)
        ok = learn(self.ears, lambda i, line, how="": self.show(f"“{line}”", f"{i + 1} of 4: read this out loud, {how}", 30))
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
        self.bar.tick(s, self.doing, self.root.winfo_x(), self.root.winfo_y(), SIZE)
        self.badge.tick(len(self.jobs.running()), self.root.winfo_x(), self.root.winfo_y(), SIZE)
        self.tick_n += 1
        if self.tick_n % 12 == 0:
            hands.note_foreground()
            full = hands.fullscreen()
            if full and not self.full:  # a film or game just took over the screen: stop talking, go to sleep and disappear
                self.full = True
                if self.ears.open or self.ears.listen_now or self.agent.busy or self.mouth.speaking or self.captions.shown:
                    self.heard("go to sleep")
                s = self.state
                self.captions.clear()
            if self.full and not full and self.later:
                self.note(self.later.pop(), 10)
                self.later.clear()
            self.full = self.ears.strict = full
            hide = full and s in ("idle", "off") and not self.captions.shown  # only "Hey Friday" brings her back during it
            if hide != self.hidden:
                self.hidden = hide
                if hide:
                    self.layer.blank()
        if self.tick_n % 60 == 0:
            self.root.attributes("-topmost", True)
        self.root.after(24 if s not in ("idle", "off") or self.blob.life > 0.02 or self.captions.shown else 200 if self.hidden else 48, self._tick)  # at rest the motion is slow: about 21 pictures a second is plenty


class _JobApp:
    """What a background job sees of the app: no voice, no captions; a question goes through the job."""

    def __init__(self, job, jobs):
        self.job, self.jobs = job, jobs

    def confirm(self, question):
        return self.jobs.ask(self.job, question)

    def __getattr__(self, _name):
        return lambda *a, **k: None


if __name__ == "__main__":
    faulthandler.enable(open(DATA / "crash.log", "a", encoding="utf-8"))  # says where, if it ever happens again
    one = socket.socket()
    try:
        one.bind(("127.0.0.1", 43219))  # only one bubble at a time
    except OSError:
        sys.exit(0)
    try:
        app = App()
        app.root.mainloop()
        app.jobs.drop()
        web.BROWSER.close()
        os._exit(0)  # closed on purpose: the guard must not open her again
    except Exception:
        log.exception("bubble crashed")
        raise
