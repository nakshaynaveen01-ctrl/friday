# Friday: what changed and why (plain English)

## Phase 1: stop the freezing, and a live words bar (18 Dec 2026)

**The problem:** Friday sometimes thought, said "Okay, stopped", and froze.

**What was found**
- Friday's "stop" list was too wide ("quiet", "enough", "never mind", "that's all" all cancelled a task), and a few phrases cancelled a job even
  when they were buried inside a longer sentence ("stop the research and then play lofi").
- Nothing recorded *why* a stop happened, so the cause could not be seen.
- While Friday was speaking, anything you said stopped her and was then run as a command, even if it was not meant for her.
- A step that hung (a stuck click, a slow page) could hold everything up. There was no check that the listening part was still alive.

**What changed**
1. **Only a whole sentence cancels.** "stop", "cancel", "ruko", "bas" (with "please", "it", "now", "Friday" around them). The same words inside a
   longer sentence never cancel ("please stop the music", "I can't stop laughing"). "Sleep" is the only thing that puts Friday to sleep.
2. **A private stop log** (`memory/desktop/stops.log`, this laptop only, never uploaded): every stop, cancel, Esc, orb click, "instead" and
   watchdog restart is written with the exact words and what Friday was doing at that moment.
3. **While Friday speaks she only listens for her name or a bare stop word.** "Friday, wait" or "stop" interrupts her. Anything else is ignored
   and she carries on.
4. **Time limits.** A step gets 30 seconds (slow ones such as asking Claude or playing a song get 2 minutes). A hung step is skipped and Friday
   says so; steps that only look (see, look) are tried once more. A whole task gets 3 minutes. Background jobs keep their longer limit.
5. **Watchdog.** Every 10 seconds it checks the listening loop. If it has died, or has not been seen for over 10 seconds, a fresh one takes
   over and a line is written to the stop log.
6. **Never silent.** If a task ends with nothing to say, Friday says "I couldn't finish that one, Pookie. Say it again?".
7. **Live words bar.** A small bar above the orb shows your words as you speak and a status line (Listening / Thinking / Doing: ... /
   Speaking). It fades 3 seconds after you stop, stays on top, never takes focus and lets clicks pass through. Your words are only shown in a
   conversation, never from talk in the room while she is asleep.

**Tested:** 22 spoken sentences through the old and new stop rules (8 wrong before, 0 wrong after), a fake hung step, a fake dead listening loop,
the bar's timing and click-through, with all real actions blocked. **Not tested by me:** real voice in your room.

**Still open after Phase 1:** "bas karo yaar" does not cancel (only the bare word "bas" does), by your choice.

**Change to Phase 1 (same evening):** you asked that Friday stop and listen when you speak. She now stops the moment she hears you over her, and what you
say is accepted if it is **your verified voice** (or starts with "Friday", or is a bare stop word). Other voices and her own echo still don't stop her.

## Phase 2: reliable AI models (18 Dec 2026)

**The problem:** about 400 model failures behind 176 answers (256 rate limits, 140 refused connections, 41 "too large"), and 29 answers over 15 seconds.

**What changed**
1. **Instant failover.** A failed model rests and the next one starts at once; the same model is never tried again for the same request. Rest times:
   20 s for a rate limit (or the time the error asks for), 60 s for overload, 45 s for a timeout, 10 s for a refused online connection,
   90 s when FreeLLMAPI itself is down, 120 s for "too large", 60 s for a bad request. If every model is resting, the one nearest to ready is tried
   rather than giving up. A slow model is joined by the next after 0.9 s and the first answer wins.
2. **A log of who answered:** `answered by gpt-oss-120b in 0.6 s (2 tried first)`, and `streamed by ...` for spoken answers. Log only.
3. **FreeLLMAPI keeps itself alive.** The orb starts it (minimised) if it is not running and checks it every 30 seconds. Down: started. Running but
   not answering for three checks: stopped and started. If it keeps dying (three starts in ten minutes) Friday stops trying for ten minutes.
4. **Two tiers.** Hard thinking and writing (drafts, long requests) go to the big models first (gpt-oss-120b, gemma-4-31b-it, qwen3.8-27b);
   everything else to the quick ones. Claude is used only when you say "ask Claude", as before.
5. **Task type by keywords first** (music, messaging, files, accounts, PC action, question); a small fast model is asked only when the words are
   unclear (2.5 s limit, otherwise every tool is offered).
6. **Only the tools for that kind of request are sent**, in short form, and every request is kept under 16,000 characters (long tool output is cut
   first, then the oldest history; the system prompt and your newest words always stay).
7. **Speed:** an instant "On it" for requests that take a moment (not for plain talk), and plain answers are spoken sentence by sentence as the
   model writes them instead of after the whole reply.

**Measured:** tool list sent per action request 6,320 characters before, 4,350 on average after (31% smaller, about 490 tokens). The model layer on
30 sample commands, run once calm and once as a burst, showed **no clear speed difference** (median about 0.65 s both before and after; the
run-to-run noise from your free quotas was bigger than any difference). The slow answers you see (15 s and more) come from the number of steps in a
task and from the PC actions, which is Phase 3. I also tried three extra fallback models and left them out: two hang for 20 s and one does not exist.
