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
