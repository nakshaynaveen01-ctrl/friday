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

## Phase 3: faster, more reliable PC actions (19 Dec 2026)

**The problem:** about 40% of clicks and every typing step failed in the log, and actions felt slow.

**What was found (the big one):** the Windows-accessibility library Friday uses **sleeps half a second after every press, tick, selection and typed value**,
unless told not to. Every Friday click was 0.5 s of nothing. Friday now passes `waitTime=0` and checks the window for its change instead.

**What changed**
1. **No half-second nap per action** (above), and the other fixed waits replaced by waiting for the window to change: `settle()` finishes as soon as the
   window changed and is still (or after 0.2 s if nothing changed); looking at a page polls every 0.05 s; after clicking a box Friday waits until it
   really has the keyboard focus; a typed value is read back until the box holds it.
2. **Direct find.** To press "Beta" Friday asks Windows for just that visible button (about 0.07 s) instead of reading the whole window. If there isn't
   exactly one match she falls back to the full scan as before.
3. **Remembered button names** for WhatsApp, Brave/Chrome, Spotify and File Explorer (`memory/desktop/ui-cache.json`, this laptop only): only labels of
   buttons, tabs, menu items, check boxes and search boxes, never chat names, list rows, page text or anything with a number in it.
4. **Typing with no box chosen:** if exactly one text box is on the screen Friday uses it, instead of failing with "No text box is selected". With
   several she says so.
5. **A press waits for a slow button.** Just after a press, a button that isn't there yet is waited for (up to 1.5 s); otherwise "not there" is said
   within 0.3 s.
6. **A stale click is found again by name.** If the screen moved on since she last looked ("page changed", "not under the pointer"), the same button
   is looked up again by its name once.
7. **Failure reasons in the log:** `step click: failed (covered)` with codes such as page-changed, covered, no-such-element, no-text-box,
   not-sure-which, blocked, too-slow. No screen text.
8. **A ready-made routine:** "open the chat with <name>" opens WhatsApp, searches, and opens that one chat (it never types a message or sends anything).
   Calls use the same routine.

**Measured** on a test window of our own and a fresh Calculator (15 tasks, mouse fallback off, run twice each):

| | Before | After |
|---|---|---|
| Tasks that worked | 14 of 15 | 15 of 15 |
| Average time per task | 1.30 s | 0.41 s |
| Press a button / type in a box | about 0.65 s | about 0.2 s |
| Calculator 5 + 3 = (five presses) | about 2.9 s | about 0.35 s |

**Not measured:** the real WhatsApp, Spotify and Brave windows (I don't touch your windows), so the gain there is expected, not proven. Steps are not yet
re-run automatically when an acknowledged press changes nothing visible, because a repeat could do the same thing twice (a second download, say); that
case is still reported to the model as before.

## Phase 4: voice, mic and music (19 Dec 2026)

**What changed**
1. **Voice sample, 4 conditions.** Right-click the orb, then "learn my voice". It now asks for 4 lines: normal, quietly, from across the room, with music or TV on. A voiceprint is saved for each, and she matches against the best of them. Numbers only, never audio. The previous print is kept as `owner.old.npy` so a bad re-record can be undone.
2. **Lower bar, and a question instead of a wall.** Full sentences need 0.42 (was 0.50), short phrases 0.30 (was 0.35). A score just under the bar (within 0.08) no longer gets silently ignored: she asks **"Pookie, is that you?"** and carries on only after your "yes". A clear mismatch is still ignored with no question. "Stop" still works from anyone.
3. **Mic auto-reconnect.** A dropped mic is reopened quietly. After 2 failures in a row she says "I can't reach the microphone, Pookie. I'll keep trying." and backs off to every 5 s after 5 failures. The log says "the microphone is back" when it returns.
4. **Music check + one retry.** She already checked Windows audio for sound from Spotify/Brave on the speakers Windows uses. New: if nothing is audible she retries once, then says "I tried twice, but X isn't playing". No pointless retry for "playing on another device".
5. **Contact names.** The speech model can't take a custom word list, so the names harvested from your WhatsApp chat list (`contacts.json`) are matched by sound after listening. Now also when a name is said alone or after "open chat", "who is", "where is" and similar. Stays on this laptop.

**Tests:** 4 new automated tests (voice bands and re-record backup, "is that you?" yes/no/mismatch, music retry, names). Everything passes.

**Not measured (needs you in the room):** the re-record itself, the real score numbers on your voice, and the question prompt. Before re-recording there was no owner print at all (the lock was effectively off), so there is no before/after number yet.

**Mic power saving (guidance, nothing changed):** Windows may switch a USB mic off to save power. To stop that: Device Manager, "Universal Serial Bus controllers", each "USB Root Hub", Properties, Power Management, untick "Allow the computer to turn off this device". Also Settings, System, Power, USB settings, "USB selective suspend" Disabled. I did not change these.

**Known limit:** the "yes" to "is that you?" is too short to voice-check, so someone else nearby could say it.

## Phase 5: better background jobs (19 Dec 2026)

**What changed**
1. **Jobs panel + orb badge.** Say "show my jobs", right-click the orb, "Show my jobs", or click the small gold number that appears on the orb while jobs run. Each job: name, status (working / paused / needs your yes / finished / stuck / cancelled), progress bar with %, time running, and Pause / Resume / Cancel / Show buttons.
2. **Progress %.** Jobs now report which plan step they are on; progress is steps done out of the plan (capped at 95% until finished). If a job never reports a step, it falls back to a rough guess from the steps taken, so treat it as "about".
3. **Voice control:** "pause the dashcam job", "resume the dashcam job", "cancel the wristband job", "show me the dashcam job". A bare "pause" or "continue" is NOT taken for a job (it stays the music). "How is it going" now says the percent.
4. **Finishing:** Windows notification, plus a spoken "Pookie, X is done" that waits until you're not mid-sentence, on a call, or answering a question. If parts weren't finished she says how many.
5. **Results folder:** `Documents\Friday Jobs`, one page per job named by date and task. "Show me [job]" opens it, also after a restart.
6. **Jobs survive a restart.** Plan, kept facts and progress are saved after every step in `memory/desktop/jobs/state`. When the orb starts she resumes unfinished jobs by herself after 30 s, from the saved plan, and says which. Saved states older than 3 days are dropped.
7. **Self-check:** before a job reports done, it re-reads the goal part by part, does what is missing, or finishes with a "## Not finished" list.
8. **Claude only when you say so:** a job uses Claude (one call to write the final work from the kept facts) only if the goal says "use Claude". Everything else runs on the free models. If Claude can't be reached, the free draft stands.

**Tests:** 5 new automated tests (progress, pause/resume/cancel and names, save + resume + results folder, Claude opt-in, notification safety, pause really blocks a job). All pass; the panel and badge also opened and closed without errors on a hidden window.

**Not tested:** a real Windows notification (I didn't pop one on your screen), what the panel looks like, a real restart with a real job in flight, real model behaviour of "on_step" and the self-check.

**Limits:** the job that resumes starts a fresh model conversation with the saved plan and facts; pages it had open are not reopened. A job paused by hand is not auto-resumed after a restart.

## Phase 6: real phone calls (Plivo, on Render) (19 Dec 2026)

**Status: built and tested with a fake phone company. Not live yet: it needs your Plivo account, number and keys (see `PHONE-SETUP.md`). Nothing was dialled and nothing was bought.**

**What changed**
1. **Outgoing** ("Friday, call Reyaansh about the samples"): the orb checks it has a saved number, reads it back ("Call Reyaansh on +91 98765 43210 about samples? I'll say I'm your AI assistant") and dials only after your yes. The online copy rings through Plivo. She opens with the fixed line "Hi, this is Friday, Pookie's AI assistant. I'm calling about ...", talks, then WhatsApps you a summary and saves a note in `Documents\Friday Calls` (summary + what was said). The orb also says the gist when you're free.
2. **Numbers:** you say "Reyaansh's number is 98765 43210"; she reads it back and saves it only on your yes, in `memory/desktop/phone-contacts.json` (this laptop only, not on GitHub). Two people with the same first name: she asks for the full name, never guesses.
3. **Incoming:** forward your calls to the Plivo number. She greets ("Pookie can't pick up right now. May I take a message?"), asks who and why, thanks them, then texts you the summary. She answers nothing else.
4. **Languages:** English, Hindi (Devanagari) and Hinglish. If the caller speaks Hindi, the listening and speaking switch to Hindi.
5. **Safety, in code and not only in the model's instructions:**
   - 5 minutes per call (Plivo cuts it too), 10 calls a day, 12 turns.
   - Numbers must be a normal phone number: no 112/100, toll-free, 1860 or 140 numbers.
   - Topics about payments or codes are refused before dialling.
   - If the model ever agrees to something, accepts to pay or asks for an OTP/card/password, its reply is replaced with a refusal and the call ends. If the other person offers a secret, the call ends politely.
   - Webhooks carry a secret in the address; wrong secret gets 403.
   - Always says she's an AI. Free models only, never your Claude usage.
6. **Works with the laptop off** for incoming calls (Render). Outgoing calls start from the orb, so the laptop must be on.

**Tests:** 13 server tests (`node test_phone.mjs`: limits, secret, opener, summary once, guard, silence, Hindi, caps, lost hangup) and 4 orb tests. All pass. A local boot of the server answered 403 to a wrong secret and 401 without the passcode.

**Not tested (needs your account):** a real call, Plivo's real speech field name and `en-IN`/`hi-IN` support, the forwarding codes on your carrier, how natural the pauses feel.

**Old WhatsApp call code:** left in place on purpose. When real calls are set up on the online copy the orb uses them; until then WhatsApp calling still works. Remove it after a real Plivo call has worked (your OK first).

**Known limits:** no live streaming (there is a short pause before each reply); outgoing calls can't be started by WhatsApp text from your phone yet; the Plivo balance, not a bill, caps spending.

## Spotify search fix (21 Dec 2026)

**Found by the first real Spotify test** (it played a song on the speakers): "play lofi hip hop on spotify" said "I couldn't find it" and played nothing.
- **Cause:** Spotify's result buttons now are often just the title ("Play Believer"), with no "by artist". Friday scored "Believer Imagine Dragons" against "Believer" at 0.33 (cutoff 0.4), and her "results are ready" wait only counted song rows, so genre searches that return playlists never counted as ready.
- **Fix (`desktop/music.py`):** a title fully inside what was said now counts as a good match; any Play result counts as ready, but only once the search box shows what was asked. New regression test.
- **Real result after the fix:** "Playing Believer." in 9.5 s, Spotify audible on the speakers, then "Paused." and silence. The quiet click did not start the song; the second click method did.
- **Not tested for real:** resume, skip, YouTube, your own playlists. The title-only match can pick another artist's song with the same title, since the artist is not on the button.

**Same day, log bug found while restarting:** after a restart the orb ran but wrote nothing to `desktop.log`. The guard process (which restarts the orb) held the file open, and once the log reached its 500 KB limit Windows refused to rename it, so the orb's own logging silently stopped. Fixed in `desktop/common.py`: the guard no longer opens the log until it has something to say, and a failed rotation now keeps writing and retries ten minutes later. New test; the orb was restarted and logs normally.

## New orb look (21 Dec 2026)

Redrawn from two reference pictures (`desktop/blob.py`). A turning sphere of ~520 points; a hot white-blue core with 130 rays that lengthen with the voice; a ragged pink edge; six dotted rings that fold into a new random figure (the pitch of the voice sets how many lobes) at every voice onset and every ~6.5 s at rest; two arcs turning against each other. Calm cyan at rest, magenta while speaking. The orb window grew from 92 to 120 px (about 15 ms per frame).
**Not tested:** with a real voice, and how the live-words bar and jobs badge sit around the bigger orb. Tone-down knobs: core brightness and ray length in `Blob.step`.

## Friday notes: functional fixes only (21 Dec 2026)
Fixed F120, F122 (Spotify "couldn't find", see the Spotify fix above) and F121 (53 s: a failed play was tried twice). A slow failure (over 12 s) is no longer retried and the button waits are shorter. Orb animation drawing sped up (9.3 to 7.5 ms per frame, same picture). New resting look for the orb: soft breathing core, sweeping crescent of rays, ripples running through the rings; the speaking animation is unchanged. Other notes left open on purpose (mishearings, "can't do" ideas, calls).

**Resting look, second version (21 Dec 2026):** from a new reference picture. At rest the orb is a glass globe with a web of links that keeps rewiring as its points drift, an amber glow drifting round one edge, faint dust, and two thin orbit lines. The earlier teal glow and ray crescent are almost gone at rest. The speaking animation is unchanged (at most 2 of 255 per pixel). Drawing is faster (rest 17.4 to 12.3 ms per frame) and the idle orb now draws at about 21 fps (was 28). Seen only in simulated frames and in the live orb while speaking; the live resting look was not looked at.

## Music: background and right artist (21 Dec 2026)
- **Went to the front page:** Spotify pulls itself to the front when it is sent a search or starts a song (measured: 1.2 s after the search), and Friday only gave the screen back at the very end. Now a small watcher gives the screen straight back to the window you were in, so Spotify is on top for about 0.2 s instead of the whole 10 s.
- **Wrong artist ("Eleanor Rigby by the Beatles" played someone else's):** Spotify shows the artist as a link beside each title, and Friday ignored it, so the plain-titled Cody Fry song beat "Eleanor Rigby - Remastered 2009". Now the artist is read from the page and counts in the match; "- Remastered 2009 / 2022 Mix / (feat. ...)" is ignored when comparing titles; karaoke, cover, tribute and instrumental versions lose points unless you asked for them. With no artist said she still takes Spotify's first result.
- **Stale results race:** the search box changes at once but the rows arrive later, so "Let It Be by the Beatles" was once "not found". She now waits until the rows are new and have stopped changing.
- **Click order:** the posted click goes first (the quiet press never started a song on Spotify in real runs).
- **Real runs (your Spotify, each paused after it started):** Let It Be, Eleanor Rigby, Hey Jude (Beatles) and Believer (Imagine Dragons) all played the right artist and your window was back in front each time. About 8 to 10 s per song.
- **Not covered:** YouTube plays still open a browser tab in front (that path is not changed); if two artists have the same song and you name neither, she takes Spotify's first result.

## Music: "just play it" (21 Dec 2026)
Pookie: "Couldn't find the song on Spotify. Just play the goddamn song."
- **Top result fallback:** if no result matches the request well, she now plays Spotify's own first result (its search is fuzzy and usually right) and says so: "I wasn't sure which one you meant, so I played Spotify's top result: X". It is skipped if the rows on the page did not change (old results are never played).
- **YouTube fallback:** if Spotify truly has nothing, she puts it on YouTube ("It wasn't on Spotify, so I put it on YouTube"), unless Pookie said "on Spotify" in the request. YouTube opens a browser tab in front.
- **Readiness:** the search box value is decoded before comparing, and after 4 s the new rows alone are enough, so a title the box shows differently no longer blocks the search.
- **Diagnosis:** the last request and what happened are kept in `memory/desktop/music-last.json` (this laptop only, overwritten each time, not on GitHub), so a failure can be read afterwards.
- **Real runs (Spotify only, each paused after it started):** a badly misspelled "Eleanor Rigbee Beetles" played the Beatles' Eleanor Rigby; "Naane Varuvean" played Sathyaprakash's Naan Varuvean; "Levitating Dua Lipa" played Dua Lipa's Levitating. 8 to 10 s each; the window you were in stayed in front.
- **Not verified:** the exact request that failed for Pookie (the log did not keep the words); the top-result and YouTube paths were unit-tested but not triggered live.

## Music: play Spotify's "Top result" (21 Dec 2026)
Pookie sent a screenshot of the Top result card (Stick Season, Song, Noah Kahan) and said "make it play the top one".
- **Cause:** the card's big green button is named just "Play" (no song name), and Friday only looked for "Play <song>" buttons, so she never saw the card and always picked a row below it (for "Stick Season" that was Deeps' "Her Version").
- **Fix:** after a search she finds the Top result card (the song/artist/album details after the filter chips) and presses its Play button; if the card has not been drawn yet she waits up to 2.5 s for it (the rows are drawn first). If no card exists she uses the artist-aware row matching and then Spotify's first row. She says what played: "Playing Stick Season by Noah Kahan."
- **Also fixed:** "already playing" now has to match both ways, so a different version of the song (Her Version) no longer counts as the song you asked for and the search still happens.
- **Real runs:** "Stick Season" -> Noah Kahan - Stick Season (12 s); "Levitating" -> Dua Lipa - Levitating (6 s); "Eleanor Rigby by the Beatles" -> The Beatles - Eleanor Rigby (5 s).
- **Limit:** if the top card is an artist, album or playlist (you said a name that is an artist), she plays that card's own Play (the artist's top songs, or the album).

## WhatsApp messages (21 Dec 2026)
Pookie: "It doesn't send WhatsApp messages. It just says on it, on it, on it."
- **Cause:** there was no send function. A request to message someone went to the AI model, which tried to click and type step by step (log: `type_text: failed (covered)`, `click: failed (no-effect)`) while the free models were rate-limited (429) and slow (14 to 22 s, or "free brains are busy"). Each retry repeated "On it".
- **New ready-made routine (no model):** `desktop/wasend.py` understands "send Reyaansh a message saying ...", "send a WhatsApp message to Priya that ...", "message Anil: ...", "tell Sneha that ...". She reads it back ("Send this to Reyaansh on WhatsApp: ... Say yes to send"), sends only after Pookie's spoken yes, opens the chat (exactly one match or she stops and says so), types into the "Type a message" box, presses Enter, and then checks the message is in the chat; if she cannot see it she says so instead of claiming it was sent.
- **Backup for other phrasings:** a `send_whatsapp` tool for the model, offered only when Pookie's own words ask to send/message/text/tell, never for a background job or a web page.
- **Refused:** messages that contain codes, passwords, card details (checked before asking). Names are corrected to her contacts' spelling.
- **Found by looking at the real WhatsApp window (why "she types the name and stops"):** (1) Ctrl+F is "find in this chat", not the chat search; (2) the search box has no name once it has text; (3) WhatsApp ignores a value set quietly through Windows, so the search never ran: she now types real keystrokes into it; (4) result rows are named "<name> <time> <last message>", so they are matched by the start of the name; (5) the quiet press is ignored by chat rows, so she tries quiet, then a window click, then the real mouse, checking each time that the right chat opened; (6) a chat-list filter (such as Unread) hides every other chat, so she presses "All" first; (7) the task could stay locked on another window, so she now switches to the WhatsApp window and brings it to the front before typing. She never types in a chat unless its message box says "Type a message to <that name>", and leaves any half-written draft alone.
- **Tested with fakes** (parsing, order, the yes, each press way, wrong chat, no row, draft, codes refused). **Live (21 Dec, 9:02 pm):** the whole routine ran on the real WhatsApp, on Pookie's own "Message yourself" chat only: All filter, search, row press, chat check, typing, Send, and the message was seen in the chat. Nobody else was messaged. Also fixed: WhatsApp's inner parts are not reported under the mouse pointer, so the 'is it still under the pointer' name check is skipped for such apps (the window-ownership check still guards every click).
