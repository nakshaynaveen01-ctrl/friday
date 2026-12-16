"""Asking Claude, through Pookie's own Claude Code sign-in. Only for the hard things, because it uses up their Claude limit.

Claude gets words and gives words: no tools on this PC, no files, no memory of other chats (at most, web search). Never a paid model."""
import json
import os
import re
import shutil
import subprocess
import time

from common import DATA, SETTINGS, log, save_settings

HOME, MODEL, A_DAY = DATA / "claude", "sonnet", 25
ASKED = re.compile(r"\b(ask|use|tell|get|let|with|from|to|via|through)\s+(claude|cloud|clawed|claud|clod)\b|\bclaude\b", re.I)
HOW = """
You are answering as Friday, out loud. First the spoken part: one to four natural sentences.
If they asked for something written (a pitch, an email, a plan, a prompt), then put a line with only --- and after it the full text, ready to paste.
Use only facts given here. Never invent numbers, dates, customers or results; leave a clear gap instead."""


class CantAsk(Exception):
    pass


def ask(request, persona, history=(), web=False):
    """(what to say, what to copy)"""
    exe = shutil.which("claude")
    if not exe:
        raise CantAsk("Claude isn't installed on this PC.")
    day = time.strftime("%Y-%m-%d")
    used = SETTINGS.get("claude", {})
    n = used.get("n", 0) if used.get("day") == day else 0
    if n >= SETTINGS.get("claude_a_day", A_DAY):
        raise CantAsk("I've asked Claude enough for today, so your own limit stays free.")
    HOME.mkdir(exist_ok=True)
    talk = "\n".join(f"{'Pookie' if m['role'] == 'user' else 'Friday'}: {m['content'][:500]}" for m in history[-6:])
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLAUDE", "ANTHROPIC"))}  # their normal sign-in, never an API key
    r = subprocess.run([exe, "-p", "--model", MODEL, "--effort", "low", "--safe-mode", "--strict-mcp-config", "--no-session-persistence",
                        "--tools", "WebSearch" if web else "", *(["--allowedTools", "WebSearch"] if web else []),
                        "--system-prompt", persona + HOW, "--output-format", "json"],
                       input=(f"Conversation so far:\n{talk}\n\n" if talk else "") + f"Pookie now: {request}", capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=HOME, env=env, timeout=100, creationflags=0x08000000)
    try:
        j = json.loads(r.stdout)
    except ValueError:
        j = {"is_error": True, "result": r.stdout + r.stderr}
    if j.get("is_error"):
        why = str(j.get("result", ""))
        log.warning("claude: failed")
        if re.search(r"auth|log ?in|oauth|expired", why, re.I):
            raise CantAsk("Claude is signed out on this PC. Sign in to Claude Code once and I can ask it.")
        raise CantAsk("You've hit your Claude limit for now." if re.search(r"limit|quota|429", why, re.I) else "Claude didn't answer just now.")
    SETTINGS["claude"] = {"day": day, "n": n + 1}
    save_settings()
    log.info("claude answered (%d today)", n + 1)
    say, _, copy = j["result"].strip().partition("\n---")
    return re.sub(r"[*_#`]+", "", say).strip(), copy.strip("- \n")
