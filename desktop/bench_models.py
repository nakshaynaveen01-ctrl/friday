"""Measures the model layer only: 30 sample commands, how long the first usable answer takes and how many model errors came first. No action is run and no window is touched.
Usage: python bench_models.py <folder with agent.py> <result.json>   (run it once on the old code and once on the new, then compare)"""
import json
import logging
import re
import sys
import time
import types

root, out = sys.argv[1], sys.argv[2]
sys.path.insert(0, root)
import agent  # noqa: E402

COMMANDS = [
    "how are you doing today", "tell me a joke about cats", "what's the capital of Australia", "explain what a dashcam does in simple words", "give me a tip for staying focused",
    "who won the cricket world cup in 2011", "what does photosynthesis mean", "can you tell me a fun fact", "how do I stay calm before an exam", "what should I eat for dinner tonight",
    "open the downloads folder and find the newest pdf", "play love story by taylor swift", "send a whatsapp message to Ravi saying I'll be late", "turn the volume down a bit",
    "search for the best dashcams under five thousand rupees", "rename the files in my pictures folder by date", "what's on my calendar tomorrow", "remind me to call mom at six",
    "open youtube and search for lofi beats", "click the blue button on this page", "find the invoice from last week in my email", "organise my desktop into folders",
    "write a short polite email to my professor asking for an extension", "draft a message to Reyaansh about the class tomorrow", "summarise what's on this page",
    "check the weather in Bangalore and tell me if I need an umbrella", "close this tab and open a new one", "fill in the form on this page with my name", "pause the music",
    "look up the latest news about electric cars",
]
app = types.SimpleNamespace(step=lambda *a, **k: None, filler=lambda: None, ack=lambda: None, note=lambda *a, **k: None, confirm=lambda q: False, copy=lambda t: None,
                            mouth=types.SimpleNamespace(say=lambda t: None, speaking=False), quiet=lambda: None)
a = agent.Agent(app)
errors = []


class Grab(logging.Handler):
    def emit(self, record):
        m = re.search(r": (\d{3}|\w+Error|\w+Timeout\w*|empty answer)\b", record.getMessage())
        if record.levelno >= logging.WARNING and m and "after" in record.getMessage() or "on a stream" in record.getMessage():
            errors.append(m.group(1) if m else "stream")


agent.log.addHandler(Grab())
new = hasattr(a, "_chat_stream")
rows = []
for text in COMMANDS:
    errors.clear()
    first = []
    t0 = time.time()
    if new:  # the real orb's mouth: note when the first sentence would be spoken
        a.app = types.SimpleNamespace(**{**vars(app), "mouth": types.SimpleNamespace(say=lambda t: first.append(time.time() - t0), speaking=False)})
    kind, ok, secs = "chat" if a._just_talk(text) else "action", True, None
    try:
        if kind == "chat":
            msgs = a._chat_msgs(text)
            if new:
                res = a._chat_stream(text, msgs)
                if res is False:
                    a._llm(msgs, tools=False, kind=a._kind(text))
                    secs = time.time() - t0
                else:
                    secs = first[0] if first else time.time() - t0
            else:
                a._llm(msgs, tools=False)
                secs = time.time() - t0
        else:
            msgs = a._opening(text)
            if new:
                a._llm(msgs, a._tools_for(text, small=True), a._kind(text))
            else:
                a._llm(msgs, a._tools_for(text))
            secs = time.time() - t0
    except Exception as e:  # noqa: BLE001
        ok, secs = False, time.time() - t0
        errors.append("FAILED:" + type(e).__name__)
    rows.append({"text": text, "kind": kind, "secs": round(secs, 2), "ok": ok, "errors": list(errors)})
    print(f"{'OK ' if ok else 'ERR'} {secs:5.1f}s {kind:6} errors={len(errors)} {text[:50]}", flush=True)
    time.sleep(float(sys.argv[3]) if len(sys.argv) > 3 else 2.0)
json.dump(rows, open(out, "w"), indent=1)
