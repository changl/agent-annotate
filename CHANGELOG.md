# agent-annotate — changelog

## 2.43.17

- History no longer loads the whole list of cards, of Sends and of versions. The server answers with the versions that are listed and their lines, all from one moment, so what stands there fits together. Words, dots and numbers are put right in place with every check. After a Send, a Refresh or a failed read a state is blank until it is known; the texts stay, and a line says when a read has failed. What you send yourself is there at once, also when History cannot be read. Lines from another computer (its Send, a card the agent closed, a withdrawn question) come with the next thing you do yourself or with a new version, in all lists together, so nothing moves under the pointer meanwhile. Whether an edit of a Library text has gone out ("not sent yet") is put right in place too (#40128).

## 2.43.16

- General feedback typed on a plan is in Send again when the list of plans, or the plan itself, could not be read while the page opened. A later check loads the plan, without a press; before, the words stayed out of Send until the plan was opened once. Until it is loaded, the Send window lists them under "Not in this Send" with the reason, and the line beside Send says "A plan is not loaded yet; your text is kept". Send and the page's checks never wait for that plan, and one that stays broken is asked for less and less often, once a minute in the end (agent-annotate-0bqr).

## 2.43.15

- A board can have the state `landing`: the work is done and waits for a merge or a release. The board numbers in the header count these beads as "Landing", in their own line; before, they were in no number. The line is there only when a bead is in that state, so other boards look as before. The board check writes the number into its saved summary.md too; what `annotate board` prints is as before (agent-annotate-w3qc).

## 2.43.14

- An ask card can say `evidence: yes`. When the reviewer accepts it or picks an option, the page keeps the cited section with its pictures as they were at that moment, as it does for `catalog: yes`, but files nothing in Plans. It also works on a card without options, whose answer is Accept. A card that gets the line in a later version stays the same question; an answer given before that has no pictures. With both lines the card is filed as before. In a card's JSON the field is `keep_evidence` (agent-annotate-2t43).
- Merging pages takes such kept evidence along (agent-annotate-2t43).
- In the Send window, "Discard pending" is off, and looks off, whenever Send is off after an error. The number in the header then says "?" as the window does, until the window is closed (agent-annotate-gsec).

## 2.43.13

- One Send, one number. The Send button and the Send window also count answers on a plan that is not open, and the window lists them with the name of the plan. Before, they went out without being shown. The number beside Send after it is right from the first moment; it could say 7 and change to 11 (agent-annotate-ecsz).
- The page and the server now use the same rule for what a Send takes. A second reviewer's note on a plan that is not open is no longer counted as yours, and an answer on a hidden plan has its line (agent-annotate-ecsz).
- A reopened finding whose save has not arrived waits for the next Send, as answers and notes do. When the page cannot count or show what goes out, the Send window still opens, says so, offers a reload, and Send is off (agent-annotate-ecsz).
- A comment on a place that two findings share counts once and has one line in the Send window (agent-annotate-ecsz).
- "Discard pending" also works when the only answer was given on another computer, and the line after it also counts the Library changes it took (agent-annotate-ecsz).
- Words typed on a plan that is not open and not saved are named in the Send window. They stay on this device and do not go out until you open that plan (agent-annotate-ecsz).
- Counting what waits no longer goes through the whole list once for each finding and each Library item (#40128).

## 2.43.12

- After Refresh to a new version, text that was typed but not sent can be off the screen. The line beside Send then says "Your text is still here. Show"; on a phone it stands in the bar at the bottom. Show opens the card and brings the text into view. The page never scrolls there by itself. While a Send is on its way or was refused, the line says that first. "Typed on this device" has the same Show (agent-annotate-ky7t).
- When the agent was the last to reply on an open card of an older version, the card stands under "Needs you" on every version and is counted there, like an open question. Before, it was in "Earlier feedback", which is closed at first (agent-annotate-mmz9).
- After an answer the page no longer loads the whole list of read marks again: 38 kB each time on a page with 2,500 of them. It still does when another tab or computer marked something as read (#40128).
- On a page with more than 20 versions, a visit and the regular check for news bring only the names of the older versions. Their dates and labels come when History is opened (#40128).

## 2.43.11

- On a slow line, saves and Send go first. When one takes longer than a second, pictures that are out of view wait in the room they have and come when it is done, or after a minute. A picture in view is never broken off, and one that is opened comes at once. The regular check for news no longer brings the list of plans again each time (#40128).
- General feedback on a plan, open in two tabs and sent in one, leaves the box in the other tab too, so it does not go twice. The box is not emptied while the cursor is in it, and another text with the same words stays (agent-annotate-0gxn).
- "Put it back", with two unsent texts of the same words, brings back the one that was picked (agent-annotate-0gxn).
- Refresh, pressed while the page was just checking for news, opens the version its button names. Before, it could stay on the old one (agent-annotate-gtuk).

## 2.43.10

- "Earlier feedback" comes from the server 50 cards at a time, newest first, with the next 50 when the reviewer scrolls near the end. Pages far from the screen leave the page again; a card with the reviewer's words or cursor never does. A search box above the cards looks through all of them on the server: words, a card's number, the reviewer's own answers (#40128). The browser's own search (Cmd+F) finds only the cards that are on screen or near it.
- "Not in this Send" in the Send window lists 50 cards at a time.
- An older version reads and shows its own cards, not the whole list, so the button for the version's other feedback is gone.
- What was sent on another computer shows as sent here also when the page has read more than 200 older cards, or when more than 200 old cards have typed words. Before, such a card could stay in the Send window as not sent. A link to an old card opens in that case too.
- A page that was open while its server restarted says again that something new came. Before, the button at the top counted nothing until it was pressed.
- The pencil on an answered old card opens the box where it was pressed. Before, on a wide screen, the page went to the card's version, where the box was inside a closed section.
- One card whose question or answer is stored as plain text no longer stops the page from loading, and one whose replies are stored as a number no longer stops a Send or the agent's read.

## 2.43.9

- On a slow line a save is never called "Failed to send" only because the reply is late. The card stays answered and says "Saving…", and the same save is asked again by its id until the server answers, also after a reload. Only a real refusal gives the card and the words back (agent-annotate-fx60).
- The server takes the same save twice as one: no second note and no second answer.
- Send waits for saves that are still under way and says so. A Send whose reply was lost is asked again by its id: one press, one round.
- Nothing written after the press on Send goes with that Send. It waits for the next one.
- A saved reply or note draws only its own card.

## 2.43.8

- A visit no longer opens "Earlier feedback" because it was open the last time. The old cards are read and drawn after a press, in that visit only. On a page with 27,000 cards that is 2.5 MB over the line and about 830 MB of the tab's memory saved per visit (#40128).
- A link to an old card reads that card, not the whole list, and shows it on its own version, with a button for the version's other feedback. Followed in a page that is already open, the link works for old cards too.
- Words typed on an old card bring that card alone.

## 2.43.7

- A comment the reviewer edited after it went out reaches the agent as "Edited comment: …", together with a reply on it. Before, only the reply went out, and an edit was never sent when the agent marked the comment as handled before the next Send. Moving a pin or saving without a change no longer sends the old words again, and a comment that went out can no longer be deleted (agent-annotate-9tm9).
- A reply that answers a question is one text with that answer: edited, the new words go out; deleted, nothing of it goes out (agent-annotate-5wxh).
- The Send window follows an answer or a note that was edited, added or deleted on another computer, and shows an answer together with the notes that go with it (agent-annotate-ffbu).
- An answer or a comment saved on another computer in Findings or the Library, and a comment made there on a document, counts in the Send number and stands in the Send window (agent-annotate-f53p).
- History has a line for every card and every Library edit that went out, also when the sending page had not read it yet (agent-annotate-f53p).

## 2.43.6

- With 26,000 cards loaded, a letter typed in the open Send window shows after 0.05 to 0.08 s instead of 0.4 to 1.1 s. The cards are counted once per change, and Earlier feedback is not drawn while the reviewer types (agent-annotate-vi0u).
- An answer saved on another computer redraws its own card, not the whole list, while the Send window is open.
- After a Send the window says how many went before it names what had already been sent, discarded or deleted.
- The open Send window's number of unanswered questions follows what happens on another computer.
- Findings and the Library follow an answer sent on another computer. Before, a finding stayed at "Needs you" until something else changed.
- A box with typed words, or with the cursor in it, also stays where it is when a slow document loads, when the row "Typed on this device" appears, when Findings is drawn again, and when rows come, go or change in the open Send window. That window's top stays and its list scrolls.
- A proof picture that failed to load is asked for again with the next read, and pictures that are loaded are kept.
- An answer that came as a reply no longer keeps the Send number at 1 after a Send.

## 2.43.5

- A discarded answer no longer goes out with the next Send. It stays on its card as "Discarded, not sent", leaves the count, and a separate note on the card stays. Discard also takes an answer that was discarded before this version, when pressed again (agent-annotate-x2s0).
- Discard takes no reply out of a card any more, so an open note editor always saves its own note.
- History lists what a Send really held: the choice and each note, in their exact words. A comment deleted elsewhere before the Send is not listed as sent.
- With "Earlier feedback" open, a tab reads only what changed since its last read instead of the whole list.
- Ten answers sent from another computer no longer block a page with 26,000 older cards for seconds: about 0.3 s instead of 3.6 s.
- A box with typed words, or with the cursor in it, stays where it is on the screen when a read draws around it: in the list, the Send window and the document.
- A question the agent withdrew is not open on another computer any more, unless the reviewer has words on it: then it waits for Refresh. And an answer discarded elsewhere never says "Waiting for the agent".
- The lines above kept words belong to the very question that was answered and do not contradict each other.
- In the open Send window the row being changed follows its card, and general feedback keeps the cursor.
- Cards with typed text come first when the short list asks for older cards by id.

## 2.43.4

- What was sent from another tab or computer shows as sent here without Refresh, card by card. A card being typed in is not redrawn (agent-annotate-ju28).
- The open Send window lists what its number counts, also when something changes while it is open.
- A key takes about 60 ms instead of 250 ms with 26,000 cards drawn: two unused style rules are gone, and the cards are counted once per change.
- A Send in a tab with the whole list reads that list once less before the round.
- Old drafts that no box shows any more are listed under "Typed on this device", to copy (agent-annotate-qf1j).
- "Put it back" never turns an old reply into the answer of a changed question.

## 2.43.3

- Text typed on an older card no longer makes the browser read the whole feedback list: the short list also brings the cards it is asked for by id. The rail always shows what it has, and the Send number stays steady while cards load (agent-annotate-ju28).
- The whole list may take 60 s instead of 10 s. Until it arrives, polls, saves and Send use the short list.
- Every text typed on the page is kept on the device. A text that lost its box shows on its card with "Put it back", and under "Typed on this device" (agent-annotate-qf1j).
- The open note editor keeps its words, focus and cursor through saves and redraws (agent-annotate-qf1j).
- A tab clears typed text only when the server has that very text, and never deletes newer words from another tab.

## 2.43.2

- A slow read of the whole feedback list no longer holds up saves, Sends and short reads: the server takes a snapshot under the page's lock and builds the list outside it. Readers of the same list share one build (agent-annotate-ju28).

## 2.43.1

- Saved answers stay on their cards when the read after a save is slow or fails, and an unsent choice moves with its question when a new version is published (agent-annotate-em5q).
- Send no longer stops because a newer version exists or because the read before it is slow: it waits at most 4 s, then sends. During a Send the page takes no input and every wait has a limit. A card whose save was not confirmed is held back and named, and the result says what the server confirmed (agent-annotate-em5q).
- One question holds one unsent answer per reviewer: an answer changed on an open older version replaces the one a new version already took over, so Send delivers only the newest.
- An answer or note saved on a question that a newer version withdrew stays under Ready to send until it is sent.
- The same unsent words posted again are stored once. A second identical note added before Send is therefore kept once.
- Google sign-in values load again at server start: the request now names the program, because the default Python name is refused.
- Rehearsal writes stay isolated, scratch page copies are capped, and `revive` warns about an incomplete recovery (PR 272, PR 273).
- After going back to an older version, reload open pages before pressing Send.

## 2.43.0

- Earlier feedback: a menu closed while a block was still drawing is no longer found by the browser's find, and times follow a time zone change without a reload (agent-annotate-7csf, PR 251).
- A page server's memory stays flat as agents write: on FLD's page 168 MB after 26 notes (was 1.6 GB) (agent-annotate-3ifq, PR 250).
- The first open of a page after a restart is faster: the archive is read in the background at start, and an open waits for it at most 0.5 s (FLD 1.16 s to 0.74 s) (agent-annotate-2p1s, PR 246).
- Agent inbox and resolve are faster: they read the live cards plus a small summary of the archive (FLD inbox 0.95 s to 0.45 s, resolve under 0.31 s) (agent-annotate-wk0i, PR 248).
- Publishing a new version skips the public browser check when it passed within the hour and the route is unchanged (FLD 6.8 s to 2.5 s on a copy) (agent-annotate-ok49, PR 247).

## 2.42.0

- Earlier feedback opens at once: on FLD's page it opens in 0.4 s (was 2.6 s), and every card looks exactly as before in light and dark (agent-annotate-7csf, PR 243).

## 2.41.3

- Publishing a new version of a large page does less work and no longer waits behind the server's background warm-up (agent-annotate-mac5, PR 244). On a copy of FLD's round-8 page with 4 question cards a publish takes 3.13 s (was 7.65 s); output is unchanged.

## 2.41.2

- Agent commands on large pages no longer copy every comment to build the agent's view, and `annotate inbox` reads the page once instead of three times (agent-annotate-94wz, PR 242). On a copy of FLD's page inbox takes 2.0 s (was 5.8 s) and resolve 3.3 s (was 4.8 s); output is unchanged.

## 2.41.1

- The first full Review open after a server restart no longer reads the whole cold archive when no archived item is on the requested version (agent-annotate-yj7w, PR 241). On a copy of FLD's page the Review is ready in 1.4 s (was 2.0 s); warm opens are unchanged.

## 2.41.0

- The first page open after a server restart reads a small record kept beside each cold archive generation (`.cold/<n>.open`) instead of the whole archive (agent-annotate-ifyt, PR 240). On a fresh copy of FLD's page the first card shows in 2.2 s (was 7.5 s); later opens are unchanged.

## 2.40.4

- Board discovery finds pages owned from Orca worktrees (agent-annotate-98lb, PR 232). It ran `bd -C <worktree>`, which in a worktree with no `.beads` of its own reads `~/.beads`, so every such page failed "invalid board prefix" and the agent-annotate board's home fell to an old ponytail page. Every `bd` call in board checks now runs from inside the repository, as `bd where` does. The other four boards resolve exactly as before.

## 2.40.3

- Publish compares a new version with the last one the reviewer saw (agent-annotate-j1yf). It compared with the version numbered just before, which can be a draft whose publish failed: FLD's usage audit retried v149 as v150 and v151, every topic matched the failed draft and folded into Earlier updates, and the browser check found no anchors, so each retry said "the page does not render". On a copy of that page the next version now compares with v148 and keeps 36 anchors on view (was 0). The card-round check uses the same baseline, and the browser check counts anchors inside a folded Earlier updates bar.

## 2.40.2

- Attach (2.39.0) and Milestones (2.40.0, 2.40.1) are taken back out (agent-annotate-q0x0, Chang's card #186); they were meant for the prototype only. Pages keep any milestone or attachment files already saved, and nothing reads them.

## 2.40.0

- `annotate board SLUG` lists only the follow-ups its own page holds (agent-annotate-l54v, PR #210). When several pages shared one board, it showed the page board discovery picked, so one page listed another's items with settle hints pointing there. It now keeps the page you asked for; the board check still saves to the picked page.

## 2.38.4

- Old copies of an answered card no longer pile up (agent-annotate-4jz7). Each publish that kept an answered card made a new open copy and left the older ones open, so FLD's #39252 had 104. Publish now closes the older copies whose answer the new copy shows ("Asked again in vN."; a thread the reviewer followed up after answering stays open), and `annotate resolve SLUG N` closes every open copy of the same question under N; a comment id still closes only that record. On a copy of FLD's page, resolving its 32 numbers closed 681 of 694 open copies (was 31; the 13 left ask an earlier wording of #39269), and one publish keeping #39252 left 1 open copy (was 105). `--in-version` help now says it names the resolving version.

## 2.38.3

- Annotate guide: settle what you can, card kinds, worker briefs by kind of work; the guide is smaller.

## 2.38.2

- Publish names a card it takes off the page (agent-annotate-bjdl). On a page over 40 sections, an unchanged topic whose card already has an answer moves to an archive page, and the card leaves the round. A re-posted question keeps its earlier answer, so FLD's standing card #39405 left v1206, v1213 and v1217 whenever its text did not change, with no message. Publish now warns when a card the previous version asked leaves this way, with the fix: change its topic this version.

## 2.38.1

- Session start counts what waits on you without copying the whole store (agent-annotate-w5qi). Every Claude Code and Codex start deep-copied all of FLD's 11,500 items to find 13; it now copies only items that can still wait, as `hook-check` does. The cold part is still read: a reviewer's unsent archive or discarded first answer can wait from there. On a copy of FLD: 0.54 to 0.21 s alone; under a bounded busy load (load 55–64), 7.2–9.6 to 3.2–4.5 s. The count is the same on all 22 pages on the M1 Max.

## 2.38.0

- Send reads projects.toml once, not once per item (agent-annotate-0xod). Each reviewer-alias check parsed the file again, about 1,860 times per Send on FLD. The parse is now kept until the file changes. On a copy of FLD, `api/push-session` drops from 423 to 169 ms server CPU.
- Settled feedback leaves comments.json in batches of 200 items at most (agent-annotate-0xod). The batch was a tenth of the cold part, so it grew with history: FLD kept 720 settled items (1.2 MB) in every read and write. The next publish moves them out (FLD copy: 1,871 → 1,143 items, 6.3 → 5.2 MB). On a copy of FLD with both changes, at load 14–20: Send 2.42 → 1.86 s, server CPU 1.90 → 1.37 s; reload 2.40 → 1.77 s.
- `scripts/bench_send_e2e.py` times reload, answer and Send on a private copy of a page in headless Chrome, with each request's wall time and server CPU; `--routes` profiles the routes one at a time.
- A round notice gets through on a loaded Mac (agent-annotate-z1di). `hook-check` copied all 10,947 decision items of FLD's store to count its 1,163 live cards; at load 250 that ran past Claude Code's 5 s kill, which discarded the notice. It now skips settled items and the bulk no count reads (on a copy of FLD: 1.7 to 1.0 s CPU; at load 250, 3 to 81 s down to 1.4 to 2.6 s; same notice). Card details are read in a child process and must be ready 2 s after the hook starts, or the notice goes out without them. Cursors move only after the notice is written, so a killed hook's notice comes on the next prompt. The per-session lock is an flock: a killed hook's lock goes with it, and a live one is never taken over.

## 2.37.0

- `api/categories` after a save counts only comments.json's items (agent-annotate-uzd.10). What the cold generation contributes is counted once per generation and reader kind and reused; on a copy of FLD the call after a save drops from about 220 to 65 ms CPU. Every count and plan is byte-identical to a full recount, for page and agent readers.
- Send reads the page back once (agent-annotate-uzd.10). It no longer reads the store right after submitting and then again with the read state, and the page shows that read instead of reloading everything. It also skips the store read before submitting when no draft was saved since its own poll. On a copy of FLD, after the confirm: 8 requests instead of 12, 5 one after another instead of 7. Discard reads the page back once, too. A read of that read-back that fails is read again before the page shows the result; the reads that succeeded are reused. If the store read fails again, the next store read asked after the Send or Discard succeeded that succeeds, a poll's included and even one that lands before the read-back fails, shows the store; a poll asked before it cannot. Each store read is numbered when it is asked (a poll's when it asks `/api/poll`), and only the newest asked reaches the page.
- A tab's poll is one request (agent-annotate-uzd.10). `GET /api/poll?u=…` answers the ETag each of the tab's last poll reads would have now, stamping every file once for all of them. When nothing changed, it is a 304 with no body. Otherwise the page re-reads only the reads whose ETag moved. On FLD an unchanged poll goes from 6 requests and 4.3 KB to 1 request and 0.7 KB, and from about 110 to 51 ms server CPU per open tab. The old endpoints are unchanged. A page facing an older server gets a 404 and goes back to them.
- Marking items read answers the counts (agent-annotate-uzd.10). `POST /api/read-state?counts=1` returns `api/categories` after the mark, with the same body and ETag, so the counts read 250 ms later is gone. An answer makes 7 requests instead of 8, and a loose note 3 instead of 4. If a counts read asked after the mark answers first with other counts, the page reads the counts once more.
- The host check reports a Mac whose load per core is at or above wm-test's admission limit for the M1 Max (2.5) for 30 min, not only one at 80% CPU or memory (agent-annotate-98w). The M1 Max 16 ran at about 75% CPU, load 15.6 per core and swapping, and was never reported. The report gives the load per core next to CPU and memory, and names the biggest memory users next to the biggest CPU users (for example "fseventsd 22.0 GB"). The limit is a fixed 2.5, so a failed sample cannot move it; the memory list is optional and a failure in it never costs the busy warning or the CPU list.
- The host check's launchd job runs at Standard priority, not Background (`scripts/launchd/com.changlee.annotate-host-backlog.plist`, now in the repo). Under Background an overloaded M1 Max starved it: sampling the Macs, reading Orca and the upload timed out on the very runs that should have reported the load, and the gaps they left restarted the busy clock. The sweep job made the same move earlier.

## 2.36.0

- Saves cost about half as much server CPU on page.db (agent-annotate-uzd.10). A save rewrites comments.json from each item's stored bytes and serializes only the items that changed; Send adds just its new round rows to page.db instead of re-reading rounds.ndjson; History reads rounds.ndjson once and then only its new lines; a page poll re-stamps only changed items. On a copy of FLD: save answer 57 → 31 ms CPU (2.33.0: 173), Send 235 → 172 ms (2.33.0: 648). The files written are byte-identical.
- page.db no longer keeps a stale row for an item whose JSON changed but compares equal in Python (`true` to `1`, a key moved).
- `scripts/rollout.py` no longer fails a good apply when run under `uv run` (agent-annotate-9ml). The checkout's virtualenv led PATH, so `doctor --versions` checked its `annotate` instead of the live launcher, called the Mac "not on" the new release and rolled it back, turning page.db off on every page. Its commands now run without the caller's virtualenv.

## 2.35.0

- Splitting is on (agent-annotate-uzd.9). The first page view of a page with 200 or more items moves settled feedback from older versions into `.cold/<n>.json`; saves, refresh and Send then read and write the smaller comments.json. To roll back, install 2.34.0: it reads split pages, so no data changes. Apply 2.34.0 first: `scripts/rollout.py` refuses this release over anything older.

## 2.34.0

- Every reader and writer handles a split page (agent-annotate-uzd.9, first of two releases). This release never splits: writers still write one comments.json. 2.35.0 turns splitting on, so rolling 2.35.0 back to this release touches no data.
- A split page keeps settled feedback from older versions (done, answered, not waiting on anyone) in `.cold/<n>.json`. Generations are numbered, read-only (comments.json's read bits, so 0400 when it is private), written once, and never renamed or reused; comments.json names one and its digest. The digest is checked on the first read and the parse is cached by the file's stat; every cache over merged data includes that stat. A generation is removed an hour after comments.json stopped naming it; the server keeps at most two parsed generations per page.
- A missing or changed generation is one error, `earlier feedback is unreadable`. The server answers 500 and refuses writes. `annotate eval`, `annotate metrics`, the CLI and the comment-bus hook report the page as unreadable rather than as a page with fewer comments.
- A comments.json that exists but cannot be read or parsed no longer reads as empty: a save fails with an error and nothing is written, and a page view gets an error and caches nothing, so the next request reads the file again. In 2.33.0 an I/O error there made the next save replace the whole store with one item, and the server kept serving the empty page after the disk recovered.
- `scripts/rollout.py` applies a release that splits (2.35.0 or later) only over 2.34.0 or later. Once one is installed it keeps a floor of 2.34.0 on that Mac (synced to disk with its directory) and refuses anything older, whether or not a page is split yet.
- `scripts/rollout.py` runs one apply or rollback per Mac at a time: a second one is refused while the first holds `rollout.lock` in its state folder. `plan` reports what `apply` refuses: a release below the floor, or a splitting release over one older than 2.34.0.
- On another Mac, the controller already there (`rollout.py`, its release in `controller.json`) takes the requested release as data. Under the same lock it replaces itself only with a release newer than both the floor and its own, so `plan` or `apply` of an older release never swaps in an updater that ignores the floor, even while another apply raises it. Only 2.34.0 or later places a first controller: each request downloads it into a folder of its own and checks it, and the download places itself under the same lock, after checking again that none is placed, writing `controller.json` last. A missing, empty or cut-off `controller.json` means no controller, so the next such apply places it again; until then, `rollback` and older releases are refused there.
- Save receipts and bus events show the request's own write, never a later writer's (also in 2.33.0).
- `annotate close` archives a card only if it is still unanswered and old enough when its archive is written; a card answered meanwhile is left for Send and listed.

## 2.33.0

- Pages open 2–5x faster (agent-annotate-uzd). The first reads leave from the HTML head, a server thread rebuilds the page's answers after each change, the categories answer is reused until its inputs change, and stamped assets are gzipped once. On sandbox copies under load 17–50, an FLD cold open went from 2.7 s to 1.0 s, and a warm open from 2.3 s to 0.65 s.
- The page watchdog costs half as much (agent-annotate-v02). It ran every minute at 1.33 s CPU and 15 child processes on the busy M1 Max. On macOS it now reads every process's exact argv in one in-process pass instead of `ps` and `pgrep`, and skips pages with no document before listing anything. One real pass now takes 0.62 s CPU and 10 children.
- The prompt hook no longer imports the full CLI or the update checker: 172 → 113 ms median per prompt on the M1 Max. It needs the reinstall that comes with this release (new entry point).
- Backlog watch: Chang gets mail when Windmill work, page Sends or Orca mail wait too long.

## 2.32.16

- A stalled Mac no longer holds every prompt for 30 s (agent-annotate-lku). Each prompt waits for the annotate prompt hook. `annotate hook-check` now skips building the full command parser, and the version notice scans the pages once per session instead of on every prompt. A new install gives the prompt hook a 5 s timeout; other hooks keep 30 s. Existing timeouts are not rewritten. On 2026-11-24, while a system process kept the M1 Max at load 280–565, every prompt timed out on this hook.

## 2.32.15

- A page on page.db no longer freezes when a category poll and a read-state save arrive together (agent-annotate-azq). The poll held the store lock and waited for the read-state lock; the save held the read-state lock and waited for the store lock. Every later request, including Send, then queued behind them forever. The poll now reads the atomically replaced read-state file without that lock. On 2026-11-24 this froze the Rebex page twice within minutes, and Send could not go out. Page servers now dump all Python thread stacks to the page log on SIGUSR1.

## 2.32.14

- A page owner that resumed in a new terminal keeps its page when another session publishes to it (agent-annotate-akg). Before a publish takes over a page whose recorded owner process has exited, it looks for the same owner session live in its original Orca worktree; if found, the page rebinds to that terminal and pending Sends go there. On 2026-11-24 an image worker's section publish took over the Rebex page this way after its orchestrator resumed, and two Sends (10 answers) went to the worker instead. A truly departed owner is still taken over as before.

## 2.32.13

- Opening Earlier feedback keeps what the page already shows (agent-annotate-1us, PR #168). The first read carries a small mark; opening Earlier adds only older cards unchanged since that mark, plus a card a link or a saved draft points at, and holds anything newer behind Refresh. A late full response no longer overwrites a newer cached read. After a server restart the mark is unknown and the page loads the full store as before; startup keeps a newly published Review question behind Refresh. Accepted difference: after a restart, a note deleted in another tab disappears when Earlier opens.

## 2.32.12

- Pages open faster (agent-annotate-uzd, part 2). The server reuses per-open work while its inputs are unchanged: shell asset stamps, `copy.json` validation, the content document and its asks, the plan list with topics, category counts, and the approval seal. Re-opening the same version no longer appends `seen_updated`, which forced a full History rebuild (1–4 s on FLD) during the first screen. Preview images named by hash are immutable. In the browser, the meta and seen reads start at load, `/api/copy` is read once, unchanged first reads come back as 304s, the document request leaves before the rail renders, and tables are measured in one layout. Sandbox copies at load 230–450, main → this release: FLD warm 5.9 → 1.2 s, cold 12.5 → 3.3 s; Rebex warm 7.3 → 0.7 s, cold 9.4 → 1.3 s.
- Startup settles on one version for store, metadata and document, so a question reissued while the page opens takes its draft and Send on the shown version; a Send from Plans with stale Review feedback sends the reviewer to Open Review and Refresh.

## 2.32.11

- Slow responses to unchanged or rejected Answer later, decision, and Send requests no longer hold the page-store lock.
- `api/history?latest=1`, which every page open calls, builds only the last Send instead of the whole History. It was the slowest request on the 2026-11-24 all-page check (FLD 4.3 s cold). On a copy of the FLD page under heavy load: cold 15.6 s → 2.7 s, server CPU 976 ms → 107 ms, same response bytes. Its cache follows the store backend and source files, so archiving a SQLite page's bus or a read-state write during the read no longer matters.

## 2.32.10

- A slow or abandoned download no longer holds up the page's other requests: the server releases the page-store lock before it writes a response, and closes cancelled connections quietly instead of answering them with a second, failing 500. A slow client used to keep every other reader of that page waiting; under load on 2026-11-24 the Rebex server logged about 380 dropped connections.
- Opening Earlier feedback loads older comments and keeps new questions on the current version behind the refresh banner.
- Pages open on the latest version's feedback. The first store read leaves out settled Review and plan feedback from older versions and sends counts in its place, so sections, badges and the unanswered warning read the same. The rest loads when the reviewer opens Earlier feedback, Not in this Send, History or an older version, follows a link to it, or has text typed on it. First read: FLD 16.2 MB → 298 KB, Rebex 2.9 MB → 196 KB; a FLD Send's traffic 49 MB → 742 KB (agent-annotate-uzd, part 1).
- A page restart waits up to 10 s (was 1 s) for the running server to identify itself. Under heavy load on 2026-11-24 live servers took 1-17 s, so the 2.32.9 rollout refused a page as "unknown occupant" and rolled back.
- `scripts/rollout.py`: the rollback restores the skills backup with tar's `tar` filter instead of `data`. The annotate skill's `state` is an absolute symlink, which `data` refuses, so the 2.32.9 rollback crashed after reinstalling the old wheel and left skills on the new version (agent-annotate-7os).

## 2.32.9

- Resumed owners come back by themselves after a restart (agent-annotate-dlj). The 2.28.3 re-bind required the same Orca terminal, but Orca relaunches each resumed pane under a new handle, so after the 2026-11-23 reboot no page re-bound and Sends queued until someone typed into the terminal. Re-binding now requires the same session and Orca worktree, and the old owner process must be gone.
- The revive watchdog (every 60 s, and at login) re-binds from outside: it finds the one live `claude`/`codex` process resumed with the owner's session id, reads its Orca terminal, re-binds, and delivers queued Sends, which start a turn. An owner re-bound with no queued Send gets one wake-up asking it to re-arm its wait loop. Two copies of one session are never bound.
- The watchdog binds a Claude process only when Claude's own session record (`sessions/<pid>.json`) names the owner's session, so a `--fork-session` copy is never bound; Codex binds only when its exact argv (read from the kernel, not `ps` text) parses as `codex [options] resume [options] ID`. Option values are consumed, so `--profile resume` is not the subcommand, and any unknown option or a fork fails closed. A prompt that mentions the id never binds. The page server appends each Send to the outbox under a short per-page outbox lock. The wake-up checks the outbox and reserves its prompt under the same lock, so a Send already made durable defers it. Just before input, the wake-up takes the locks delivery uses: each page's journal, then the tab's and its canonical page's claim locks. Under them it re-checks effective ownership (a linked tab follows its canonical owner), queued Sends and provider idle, and drops pages a successor claimed. The prompt hook settles only its own session's marker and never waits for a lock. SessionStart and watchdog re-binds merge into one wake-up, and a used wake-up is never reopened. It waits while a Send to the session is queued without a confirmed turn: it asks Orca by request ID, waits up to 5 minutes, and is skipped once a turn started or the owner read its inbox. It goes only to an owner the provider reports idle, and a user prompt first settles it. At most 3 go out per watchdog pass.
- The SessionStart hook waits up to 1 s for its payload (was 10 ms), so a slow start after a reboot still passes the session id.
- `sweep.py owners`: pages used in the last 7 days whose owner is not running, and any Sends waiting, in plain words.

## 2.32.8

- A picture inside a Markdown table cell renders as a figure (asset copy, size, caption, viewer) like an own-line picture; it used to show its raw `![…](…)` reference and its file never reached `assets/`. A cell picture that can't be shown (missing, URL, wrong type, unreadable, too big) keeps its raw text and the publish warns with the reason, never refuses. FLD's live source has about 30 cell pictures.

## 2.32.7

- Public `/annotate/auth/about`, `/annotate/auth/privacy` and `/annotate/auth/terms` pages on the Funnel host, which Google requires on the sign-in app's branding screen before it will publish the app.
- The hourly sweep's launchd job runs at `ProcessType` Standard instead of Background; under load, Background confined it to the efficiency cores and the ownership check timed out (26 times in the log, 3 of 4 runs on 2026-11-20).
- Tests only: the sign-in browser test gives Chrome's cold start its own 60 s budget; a fresh GitHub runner took up to 14.8 s to start Chrome.

## 2.32.6

- Google sign-in stays on across every way a page server starts. With a `[signin]` table in `projects.toml`, each server reads its four sign-in values from Infisical at start, through a read-only machine identity whose client JSON is in the login keychain; nothing is written to disk or passed to child processes, and values already in the environment win. An `infisical run -- annotate ...` start was lost at the next `annotate revive`, launchd start or rollout restart. While Infisical or the keychain is unavailable (offline, 5xx, 429), share links keep working and the server retries every minute. README names the right Infisical folder, `/projects/agentannotate`.

## 2.32.5

- A link or code span inside bold or italic text renders as a link or code instead of literal `[text](url)`, in headings, lists, tables and card titles and options. Emphasis skips whole code spans and links, and link URLs may hold one level of balanced parentheses; escaping and the `javascript:`/`data:` guard are unchanged. On FLD, "**[Live chat (#39122)](…)**" showed as raw markdown.
- Tests only: sign-in access is checked end to end in real Chrome on desk and phone, over plain HTTP and TLS.

## 2.32.4

- A question asked again in the same words under a new number shows the reviewer's earlier sent answer on its card, in the rail and the document ("You answered this on Nov 19: Changes needed — …"). Matching uses the displayed prompt, ignoring case and spacing; unsent and discarded picks fall back to the last sent answer. Reviewer-side only; agents write nothing new. On 2026-11-19 Rebex re-asked #352 as #367 and #355 as #364 after "Changes needed", and the repeats looked like duplicates.

## 2.32.3

- Inline pictures show at most at their natural size. Stacked compare cells and Findings proof images no longer force `width: 100%`, so a 719 px crop stops being stretched to 1400 px on a wide screen; large shots still shrink to fit the column. `image_size` reads JPEG EXIF orientation, so a turned photo no longer renders at twice its size.
- A sent answer stays with its question across versions. A new version that keeps an answered `#N` with the same prompt and choices shows it answered, and an answer sent (or changed and sent) on the older copy after a newer version went up also answers the newer copy. A changed prompt, or a choice whose label or consequence changed, is a new question and is asked again. Unsent and discarded picks never carry. On 2026-11-19 FLD #39066-39073, #39109-39113 and #39118-39119 came back undecided after a republish and were answered twice.

## 2.32.2

- `annotate board` now counts workers on every Mac. It asks this Mac, the M5 Max and the M1 Max 16 separately (`--include-remote` returned no M5 Max workers) and counts every active worker as live, `unverifiable` included, as FLD's `beads_turn.py` does. Each Mac counts once even when `ORCA_ENVIRONMENT` is set, and a task title `NAME: …` names worker `NAME`. A list limited to the caller's own Orca run, or a terminal list cut off at 1000, counts as an unchecked source, which blocks resets. On 2026-11-19 a check reported 0 of 8 FLD workers live while 16 were running on the M5 Max.

## 2.32.1

- `annotate board` only reports by default. Its two guarded bead fixes (reopen a blocked bead whose blockers are closed, reset an in-progress bead with no live worker) apply only with `ANNOTATE_BOARD_APPLY=1`, because bead writes belong to the hourly cleaner. `ANNOTATE_BOARD_DRY_RUN=1` still forces a report. On 2026-11-18 a page turn reset 7 in-progress FLD beads whose workers were live on another Mac.

## 2.32.0

- Optional Google sign-in for pages, off until `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `ANNOTATE_SESSION_KEY` and `ANNOTATE_OWNER_EMAIL` are all set. The owner sees every project; others are listed per project in `members.json` (`annotate member add|remove|list`). `#review=` links, loopback agents and tailnet identity work as before. No new dependencies.

## 2.31.4

- An ask without a `see:` line quotes only the last block of text directly above it (a paragraph, list, quote or table) plus any pictures between that block and the card, so a card at the end of a long section no longer quotes the whole section. The page server reads the stored source to tell these cards from ones with an explicit `see:`, which keep their cited quote. Agents write nothing new.

## 2.31.3

- Question cards show their own context again. An inline ask without a `see:` line quotes only the content just above it (back to the previous ask or heading), not its whole section or another card's text, and its strip stays beside its own screenshots. Broken since 2.29.0 (full section quotes visible since 2.31.0). Renderer only; agents write nothing new.

## 2.31.2

- Library builds its pending-item membership once per list render, keeping large copy libraries responsive while edits and pending comments remain under Ready to send.
- Library reviewers can approve the latest draft in one action, or edit approved copy, save a new draft and approve it. Needs you lists waiting drafts; the approval card compares them with approved text, and History includes agent drafts and approvals. Approvals go out with Send; Discard restores an unsent approval without overwriting newer statuses or removing revisions another approval references. Existing revisions stay immutable and held copy stays held.

## 2.31.1

- Board judgement runs in a separate worker; a submitted round is only the trigger. The round prompt asks the owner to have a separate worker run `annotate board`, settle each listed item and report one line. Round prompts, per-turn notices and session start no longer list stored follow-ups, so the owner's context carries one line instead of up to three items. Stored follow-ups and settling are unchanged.

## 2.31.0

- Board follow-ups survive handoffs and new sessions. `annotate board SLUG` checks that page's Beads board on an agent turn, performs FLD's guarded reopen/reset fixes on every board, and lists durable judgement items with settle commands. `--settle KEY "verdict"` records a decision without running the check; changed evidence reopens it. Board checks never run on a timer or in hooks: the hourly sweep is unchanged, and round delivery asks the agent to check the board. Delivery, per-turn notices and session start show at most three stored follow-ups plus a command for the rest. The reset guard includes ORCH assignees and requires the same missing-worker flag to persist for at least 55 minutes between turns. `board-pages.txt` beside annotate state pins a board's cards and follow-ups to an explicit page. Checks serialize per board, retain receipts, and fall back to stored items on failure. Writes use the same rules everywhere; `ANNOTATE_BOARD_DRY_RUN=1` is for tests/rehearsals. No comments.json or page.db writes are made.
- Feedback stays sendable when a newer page version arrives: text in an open card editor and saved drafts follow a reissued card's number, or send against their original version when the card is gone. Agent resolution no longer strands unsent follow-up notes; desktop Send and the phone bar use the same pending feedback.
- Show more reveals the complete evidence excerpt in question cards, in the rail and document. A 1,200-character cut in JavaScript could leave a quoted card's context ending mid-word even after expansion, as on FLD usage-audit card 53 (agent-annotate-j8g). The existing two-/four-line previews and Show less behavior stay the same.

## 2.30.0

- Rollout can move pages to `page.db` inside each verified restart: stop, import and diff, start, verify capabilities and read the latest round. Small pages go first; M1's FLD stays on JSON until an explicit move. A failed migration keeps the page on JSON and names it in the Mac's receipt. `--hold-json SLUG` keeps a page on JSON across applies; `--move-page SLUG` moves just that page later. Imports refuse paths under `/Volumes`. `doctor` and `doctor --versions` report each page's backend and any hold or refusal reason. Rollback turns databases off before installing the previous wheel; JSON exports continue in this release.
- The sweep includes M1's optional ownership-report hook. With `ANNOTATE_OWNERSHIP_MANIFEST` unset its output is unchanged; a failing helper records `ownership: error`. The helper and LaunchAgent environment remain local to M1.
- Saving a comment or reply redraws only its own card and its pins, not the whole rail. On a copy of FLD (2,388 cards), the main-thread time after each confirmed post fell from 136 ms to 35 ms (median of 7 posts, headless Chrome; docs/validation/kbv-confirmed-posts-20261109.md).

## 2.29.0

- A question you set aside with "Answer later" stays set aside when the agent asks it again in a new version. Each new version posted a fresh copy of every open question, and the copy lost the mark, so set-aside questions came back on every version (Chang #234). A question that lost its mark that way gets it back the next time it is asked. Turning Answer later off is remembered, so a re-ask keeps it in front of you.
- page.db rehearsal on copies of all 15 M1 pages (Stage 5f; docs/validation/stage5-rehearsal-20261104.md). `scripts/store_rehearsal.py copy|run` clones the pages and, on sandbox ports, imports each one, replays a round through its own server, checks the round reached the files, page.db, the inbox and the history, then turns page.db off: 15 of 15 M1 pages and 16 of 16 M5 pages (`adopt` sandboxes another Mac's copies) pass with diff 0. Fixes from it: a round holding U+2028 no longer splits in two, `db diff` on a page with a running server no longer counts bus lines appended during the check or the delivery journal, and a page write serializes only the comments that changed (FLD: 84 ms per comment instead of 129 ms; JSON 56 ms).
- Indexed reads and a stress test (Stage 5d, 5e). On a page with page.db, `inbox --unread`, the history panel and `metrics` read events from the indexed events table plus any bus lines not yet copied, instead of scanning the bus file; output is unchanged. On a copy of FLD, an unread inbox of 9,399 events takes 39 ms instead of 144 ms, and all 224 rounds 8 ms instead of 148 ms. `scripts/store_stress.py` runs 4 server threads and 4 CLI processes making 1,000 mixed writes (content stamps, comments, read state, meta, replies, rounds) and checks every write landed: 0 lost on page.db (db diff 0) and 0 on today's JSON files. The CLI's old unlocked meta write, the race `_merge_content_stamp` documents, loses about 1 write in 10 under the same load, so the test does detect lost updates. `--kill` sends kill -9 to a writer in the middle of publish-shaped transactions; all 20 kills were mid-write and every page recovered, with db diff 0 and no torn JSON.
- page.db is the backend under the store seam (Stage 5c). On a page with `page.db`, the comment-store lock is also one SQLite write transaction (`BEGIN IMMEDIATE`). Every record write inside it writes the JSON file exactly as before (hooks, monitors and older readers keep working) and stores only the rows that changed in the same commit. A transaction first takes in record files another process changed (`store_foreign_write`, counted in page.db and logged in `logs/store.log`; JSON wins) and bus lines appended since. A file written by a transaction that died before its commit is taken in as `store_recovered`. Per-file locks (meta, categories, topics, project, rounds) take the page transaction first, so every process takes locks in one order. An unreadable or oddly shaped file is kept whole, never refused. `store.snapshot()` reads page.db through one connection per process and is cached until `PRAGMA data_version` changes. `tests/test_store_sqlite.py` reruns 15 write-heavy test modules with every page on page.db and the write guard on.
- `annotate db import|diff|export|status|off` (Stage 5b, operator only, hidden from the agent's help). `db import SLUG|--all [--dry-run]` builds `page.db` (one SQLite file per page, WAL, `synchronous=FULL`) from the page's files, exports it back and compares, and only then renames it into place: `fld-stack-round8 imported · 1,916 items · 686 versions · 51,563 events · diff 0 · 1.0 s`. The files are never modified. Each JSON file keeps its own layout, so the export is byte-identical (10 of 10 FLD files). Bus lines become events in file order with their end offset; a cursor maps to the last event at or before it, and a cursor inside a line refuses the import and is listed. Pages that reuse an old number on another question (7 on Agent Annotate, 39 on rebex) import with each question kept and the count in the line. Nothing uses `page.db` yet.
- One storage seam (simplification plan Stage 5a; agent-annotate-5rq). `agent_annotate/store.py` is now the only code that writes a page's record files: comments.json, current.meta.json, `.review-drafts/vN.json`, project.json, read-state.json, seen.json, categories.json, plan-topics.json, cards.json, rounds.ndjson, the page's bus and its delivery journal. It holds today's comment-store lock (`transaction`), meta lock (`update_meta`), atomic writers and bus appends, moved without changing a byte or a lock; `tests/test_store_write_path.py` reruns the write-heavy tests with a guard in every process and fails on any record write from another module.
- A saved note edit no longer reverts to the old text. The 8 s poll and the read after Save could overlap; when the older read answered last, the page put the card back as it was before the save. Now an older read that lands after a newer one is ignored (agent-annotate-pla; the notes test's M1Max16 timeouts).
- Routine jobs are scripts (simplification plan Stage 4; agent-annotate-zsc; docs/routine-scripts.md). `scripts/rollout.py plan|apply|rollback|status` rolls a release out to one Mac in one command and prints one line. It backs up, installs the wheel with uv, syncs skills, restarts pages, checks with doctor, and rolls the whole Mac back at the first failed step. Another Mac needs `--approval`, or nothing is sent. Releases now carry `rollout.py` and list it in `SHA256SUMS`. `scripts/sweep.py beads|disk|sessions|all` prints one line per check and writes the items that need judgment to a file, which `run_summary.py` shows. An hourly launchd plist is included but not loaded. The worker brief says how to read the full-suite receipt.
- Plain-text question cards (simplification plan Stage 3a; agent-annotate-duc). An ```` ```ask ```` fence holds one card: the question on the first line, context lines, `+ Label: consequence` for the recommended option and `- Label: consequence` for the others, then optional `see: cmp:checkout, s:plan`, `impact: high`, `blocking: yes`, `catalog: yes`. Without `see:` the card cites its section. `#19012 Question?` keeps question #19012. The card becomes today's card dict (8 markup tokens instead of 76 for the same card as JSON); the ```` ```cards ```` JSON fence and `annotate ask --from cards.json` are unchanged.
- One publish command (Stage 3c). `annotate publish SLUG --from page.md` writes the next version (one past every shown, staged or saved version; v1 for a new page) and makes it live; `--stage` stages it and prints `v4 staged · show it: annotate publish SLUG --version v4`, and `publish SLUG --version v4` shows it. SLUG is a slug, PROJECT/SLUG or a page directory; `publish DIR` alone still starts the server. `new --publish` no longer needs `--version` or `--ask`: a page with cards always publishes its round.
- Annotate numbers ask cards itself (Stage 3b). At generation, under the comment-store lock, new cards take the numbers after every number the page shows (archived and legacy ones included) and every number another staged draft reserved; the draft records them as `reserved` and the stored `source/vN.md` writes them into each fence (`#46 Ship it?`), so the next version re-poses the same question. A number taken before the commit (a reviewer's pin, another publish) regenerates the draft with fresh numbers and commits again, at most twice, without output; a third conflict prints `not live: numbers kept colliding with another publish · fix: rerun the same command`. Ask cards skip the numbered-round rules (one `cards` block in Questions, strictly increasing, required evidence); JSON cards keep every rule. Old numbers, anchors and URLs never change; old servers accept the batch unchanged.
- Replace one section (Stage 3d). `annotate publish SLUG --from results.md --section Results` takes the newest source (the shown version, or a newer staged draft, named in the receipt), replaces the `##` block matched by heading text (any case) or anchor (`s:results`) with the file, and publishes the next version: `v412 live · Results replaced · 1 card #19089 · 2 kept`. A file without its own `##` keeps the original heading; its front matter overrides the base's (the base's `version` and `label` never carry over). Other sections stay byte-identical, keep their open questions with the same numbers and drop answered ones. An unknown name prints `no section "Resuls" on v411 · fix: --section one of Results, Plan, Questions for reviewer`.
- Every refusal on the publish and ask path ends in one `· fix: …` (Stage 3e), and a failed `publish --from` or `new` prints one line on stderr, the previous version still visible: `not live: card "Ship it?" cites cmp:chekout, not on this page · fix: cite one of cmp:checkout`. Several lint problems print the first with a count (`(+2 more)`). `--verbose` and `--json` keep the whole output; a failure without an error line keeps its diagnostics. `tests/test_fix_lines.py` reads every refusal on the path from the source and checks each.
- The skill and page reference teach plain cards first (Stage 3f): `annotate publish SLUG --from page.md`, `--section NAME`, an `ask` example and `#N` to keep a question; JSON cards are described as the older form. `annotate new --example` uses an `ask` card. `publish` joins the agent command list. Skill: 662 o200k tokens, 687 by the chars/4 proxy CI uses without tiktoken (budget 700).
- Rehearsal fixes (Stage 3g/3h, on copies of FLD and Agent Annotate). The stored `source/vN.md` names each image by the page's own copy (`assets/…`), so a later `--section` publish needs only the new part, not the author's screenshot files; for pages written before this, kept sections are matched with the copies their rendered section (or its archive page) shows, by file name and compare role (all 171 FLD images; 4 needed the role). A version picked automatically and taken by another publish first is picked again under the lock, and a `--section` publish is rebuilt on the version that landed, so two publishes at once both land with their own numbers and neither section is lost. An unknown section on a long page names the five closest headings and how many more.
- `scripts/bench.py --budget` measures the Stage 3 flow (Stage 3g): the round is posed with `ask` cards by `publish SLUG --from page.md` and updated with `--section`; new must-pass entries are `ask_markup` ≤ 10 tokens per card (measured 9) and `publish_small_update` input ≤ 1.2 × the changed section (measured 1.0, the untouched section checked byte-identical).

## 2.28.3

- A page poll that comes due while a document loads or a post is on its way runs a second later instead of a full 8 s cycle later, and where the last Send got to is read alongside the other poll reads instead of after them; under load two deferred polls had put a delivery receipt past 15 s. The notes test now reports the card, the open requests and any error the card shows if its save never appears (agent-annotate-pla).
- Annotate is lighter for agents (simplification plan Stages 0–1; agent-annotate-knl; Chang #184, 2026-11-04). Write commands print one line without the page's private link: `v2 live · 3 cards #1–#3`, `resolved #1–#3 in v2`, `claimed NAME`; `--verbose` keeps the old linked line and `--json` is unchanged. `inbox` prints one line per answer or note, led by its number, and ends with the exact `annotate resolve PAGE 1 2 3` line; publish, delivery and status events are hidden unless `--all-events`, and `--verbose` keeps the old table. `resolve` takes several numbers or ids in one call and checks them all before writing any. The skill is shorter and reads the page reference only when needed. On the model-free fixture, a 3-answer round goes from 5 commands / 362 tokens to 3 / 149, and session start from 1,973 to 634 tokens; FLD's last 3-answer round prints 152 tokens instead of 329.
- `scripts/orch_cost.py SESSION.jsonl [--since]` meters a coordinator transcript: cost, calls, context, wakes, category shares and annotate's per-action cost. It reproduces the plan's figures on the same copies. `scripts/bench.py --budget [--ref REF]` fails when an annotate action exceeds its budget; `tests/test_bench_budget.py` runs it.
- Closing the image viewer puts the image back where it was on screen, even when pictures above it finished loading while the viewer was open (it restored only the old scroll offset, 230 px off on a slow machine). Its test now waits for the server to confirm the comment instead of the "Sending…" card, and for started pictures to load before measuring (agent-annotate-22p).
- SessionStart (Claude Code and Codex) and Claude Code's prompt hook refresh a resumed session's page owners when the recorded process has ended, then deliver queued Sends. The session and captured terminal must match; other sessions and live owners keep their pages. Reviewers see when a Send is waiting because the agent's session is not running.

- Posting several numbered cards together on an older page keeps existing comment numbers fixed, including figure comments and archived comments. The next card no longer collides with a comment moved by the previous insertion; a conflict's suggested number can be used on retry (agent-annotate-2hk).
- Tests: full runs write merged JUnit XML, keep per-chunk logs, and print one result line with counts, duration and failing tests. Runtime tests finish and clean up their detached test servers before three browser chunks run in parallel; browser ports are leased in 18700–18799 across suites. `--workers 1` provides a serial baseline. The PR check reuses uv's cache and frozen lockfile (agent-annotate-va0).
- Carry the Windmill pilot's repository test profiles and clean-HEAD routing; `--full --local` explicitly runs on this machine without submitting a job (agent-annotate-4zw).
- Review versions appear in current, History and refresh notices only after page checks and the complete card batch succeed. A bad card, number conflict or failed check leaves the previous round visible; retry the same draft. Shown versions cannot be rewritten, republished or extended with `annotate ask`; changes and follow-up fixes use the next version. The usual `annotate new ... --publish --ask` remains one command. Optional `--fixes vN` records the earlier version in its History entry's `fixes` field for the future header indicator (agent-annotate-b93; Chang #48, 2026-11-02).
- Header (Chang, card #54; agent-annotate-av1). A refresh button sits after the tabs on every layout. Its states are in the refresh button entry above. One tap checks now and shows what waits, so typed text stays; on an older version, the tap opens the latest. Three rows above the document go: `Review · Version v646` (the tab now reads `Review v646`, or `Review v640 · older`), the delivery row `The agent has read your last Send` (the Send note now reads `Read by the agent (1) · Nov 2, 12:14 PM` instead of `Sent (1) · …`), and the grey `1 new question — show` / `Viewing … (older)` banner. On a copy of FLD, the document starts 75 px higher with nothing waiting and 124 px higher with something waiting or on an older version, in Chrome and on iPad.
- Right column (Chang, card #78; agent-annotate-mme). Feedback: Needs you comes before Answer later. Author and date ride on the card's number line, and the `agent:` prefix is gone. The rail drops the `Recommended: X` line when the option carries the Recommended tag, quotes are clamped to 2 lines, and Answer later and Evidence share a row. On FLD, each card is about 110 px shorter. History, now `Versions and what you sent`: versions come first, each row shows its own time, and an agent label repeated across versions is left out. The latest round is open without a tap, and each item is listed once with its status chip (`Waiting on agent`, `Resolved in v644`); the agent's second list of the same items is gone. The agent's progress notes fold into one row under the versions, and the arrow-key hint shows only while the list has focus.
- Refresh button and state colours (Chang #136, #123, #109; supersedes PRs #94 and #96). The refresh button turns red, with a count, only for new feedback or questions; a changed or withdrawn card alone leaves it plain. With nothing newer and nothing new it is a plain icon, and a tap reloads the same version in place, keeping typed text and the scroll position. A newer version shows its name as plain text (`v67`), never in the red pill; a newer version whose History entry `fixes` the one on screen adds `fix` in orange. Colours mean one thing everywhere: red needs you or unread; orange answered here, not sent (number chips, the Pending chip, the Ready to send count, Library's Edited); yellow the agent has it (sent, and the owner's receipt came back, not yet addressed); light green addressed (resolved, addressed by the agent, resolved in a version); grey no action (including sent without a receipt, `Recommended`, `this page`, Draft, Held back and the older-version tab label); blue only for Send, links and focus. A receipt arriving recolours the chips in place. Yellow is a step lighter than the stock warning so it stands apart from orange (Chang #148): #fed681 light, #f7d489 dark, against orange #ff9151 (1.6:1 between them, was 1.3:1). Number-chip text contrast, light and dark: red 5.5, orange 7.0, yellow 6.7 and 6.5, green 8.8 and 5.6, grey 5.7 and 6.0. The Beads link reads `Beads 5 ↗`, the ready count before the arrow, and shows Backlog, Ready, In progress and Blocked, one per line, as a tooltip on mouse hover or keyboard focus; on the iPad a tap on the count shows it and a tap elsewhere closes it, while the name and arrow open the board. Tabs stay side by side with their badges up to the width where the header truly overflows (an iPad Pro 11 in portrait keeps them); the compact layout no longer swaps them for the menu at 1023 px and below, which it had done since PR #42 (Chang #148). `/api/board` adds `counts`. History's arrow-key hint sits below the versions and shows only with keyboard focus, so it no longer moves a version under the pointer (the first click on a version was lost); the progress-notes fold keeps its own open state instead of sharing it with a module called `notes`.
- Cards in the right column and question cards in the page (Chang #172): the number chip is the first thing on each card's line, then the details; pins in the page stay on the right. The separate unread dot is gone (the chip's colour carries the state; screen readers still hear "unread"). The quoted context block loses its blue left line and gets its own background (1.3:1 against the card in both themes). The recommended option sits on light green: dark #254c43 (1.75:1 against the other options, text 8.9:1), light #b9f0d4 (text 13.9:1); its Recommended tag stays so colour is not the only sign. Needs you cards no longer carry a light blue background; the selected-quote block loses its blue line too. The quoted context's label (its section path) shows plain words: link text without the link, no bold or code marks, also when the name arrives cut short. The agent's response block on a card drops its blue frame, tint and label for the same neutral background as the context block (label 6.9:1 dark, 6.5:1 light).
- One number chip everywhere: pins in the page (on the right), question cards in the page and the right column (Chang, 2026-11-02; agent-annotate-ob7). Its colour is the state (see the state colours above; it replaces the separate Pending chip), with neutral grey darker on light and lighter on dark (a needs-you pin was 1.9:1 light and 3.4:1 dark). Numbers no longer spill out of an 18 px circle; the chip widens to fit. Pins sit in a 56 px right gutter (from 768 px up) beside what they number, so text and tables keep one left edge; tables lose their 28 px left margin. A question card drawn in the page no longer gets a second number pinned to its corner.
- Headings: a `##` is a tinted band with a 3 px accent bar at 13 px bold, folded or open. A `###` is 12.5 px bold with a 2 px accent bar (was 16 px plain, bigger than the `##`), so it still reads as a block break; a folded `###` looks the same.
- Tables: the header row steps towards the text colour (lighter than the page in dark, darker in light) with a 2 px rule. From 768 px up, a column whose cells are all 12 characters or fewer shrinks to fit on one line; one with cells up to 24 characters wraps them to about two lines instead of widening; the first column keeps at least 12em. The page guide gains a table rule for agents: at most 5 columns, a short row label first, long prose in one column, the last.

## 2.28.2

- Document: a section whose questions are all answered or set to Answer later folds to one line, its heading plus each question's state, e.g. `Old Twilio key · #2902 Revoked, Sent` (Chang, 2026-11-02; agent-annotate-8il). The section is the smallest heading block holding the question and what it cites: a `###`, or the `##` when the question cites several `###` blocks. A `##` also folds when every `###` in it folds, or when it is unchanged since the last version. A section with an open question stays open, with answered cards folded to one line inside it as before. A tap opens the whole section until the page reloads; Back to Needs you or Change opens it for good. Folding happens on load, on Send and on your own actions, never on a poll, and the card or line you acted on stays where it is on screen (iPad included). Folded sections in a row read as one list. On a copy of FLD (iPad Pro 11 portrait), the document goes from 35,368 px to 12,126 px, and the scroll to the first question you can answer now from 24,514 px to 1,393 px.
- One click on a card in the rail lands its place at the top of the document and keeps it there (Chang, 2026-11-02; agent-annotate-1yy). Before, a smooth scroll aimed once; pictures above the place, which have no size until they load (side-by-side and portrait pictures), then grew and pushed it down, so it took two or more clicks. The jump now lands at once and holds the place while pictures load and sections open, until you scroll or tap; a card in a folded section opens it. On a copy of FLD, from the top of the page, the first click left #4407 15,886 px below the screen on iPad and #3905 4,662 px below in Chrome; now every first click lands within a few pixels.
- A number in the page's own text, such as `#2752` after "Click a number to jump to it", lands its card the same way in one click, opening a folded section (Chang, 2026-11-02; agent-annotate-1yy). Before, the page's `<base>` made the link read as another page, and the click did nothing: on a copy of FLD the page stayed at the top for every number (#2752 was 5,966 px down on iPad). Now each lands at the top of the view.

## 2.28.1

- Annotate guide, step 3 "Ask at the evidence" (Chang approved card #28, 2026-11-02): "Write for a reader who has not followed the history: name things in words, not by card numbers, ids, codes, row numbers or times; say first what is being decided." The same sentence is in the Claude, Codex and plugin copies.
- Plain page text (Chang, 2026-11-01; agent-annotate-2t1). A question's quoted excerpt now carries the text only. Before, it showed a picture's controls in the middle of the quote, e.g. `IMG FAE8⤢ Full size…`.
- Baked question cards no longer end with "Answer it on the card, then press Finish review." The button is Send, and a card with no live card has nothing to answer. Pages published before this keep the line in their HTML, but the page hides it.
- Delivery is said in plain words. Banner: `The agent has read your last Send`, `The agent is working on your last Send`, `Delivered; waiting for the agent to start` (the owner's receipt confirmed it), `Saved; the agent has not been told yet`, `Saved; not yet confirmed that the agent got it` and `This page changed agents before your Send was delivered`. The technical detail moves to the banner's hover text. Cards, Send and History say `Waiting for the agent` instead of `In inbox · owner delivery pending`, and `Sent` still appears only with the owner's receipt.
- Document: a question you have answered or set aside folds to one line at its place: number, prompt cut to one line, your choice (or `Answer later`) and Sent or Pending (Chang, 2026-11-01; agent-annotate-7lj, agent-annotate-2ed). A tap opens the full card, with Change, notes, Back to Needs you, evidence and Send as before. It folds on load, on Send, and when you pick an answer or tap Answer later, never on a poll; editing a note keeps it open, and a card with unsent typed text never folds. On a copy of FLD (iPad Pro 11 portrait), the scroll from the first to the last question you can answer now: 4,836 px → 3,649 px.
- Sandbox servers refuse ports registered to other page directories, and automatic port selection skips reserved page ports.
- Card numbers are allocated under the page's store lock across authors and documents; conflicting explicit numbers name the occupied card and next free number. Older duplicates use suffixed labels (such as #41·2) without reserving new plain numbers or migrating the store; live/current cards keep the base label in CLI and browser lookups.
- Publish (`agent-annotate-ilm`): an unavailable Orca browser now skips the public check with its reason, prints the page URL and continues `--ask` after the origin and Tailscale checks pass. A rendered login, HTTP error or page without anchors still fails verification.
- Connection investigation (`agent-annotate-52s`): verified existing lazy images/previews and the 64-connection backlog on 2.28.0 with a disposable FLD copy in iPad WebKit and desktop Chrome; all 154 images loaded without HTTP errors. Bare `/annotate/` paths belong to the shared root handler, outside the page's exact Funnel route; no shared route was changed.
- Spaced projects (`agent-annotate-d8q`): default Funnel paths use a slugified project segment, while project keys and explicit path overrides stay intact. Server discovery, restart and teardown read exact process arguments so spaced paths retain their identity.
- Reviewer drafts stay private from inboxes, MCP, hooks and agent counts until the reviewer presses Send. Delivery labels require an owner-session receipt; pending or failed delivery stays plainly queued in the inbox.
- The page no longer changes under the reviewer (Chang, 2026-11-01; agent-annotate-dw4). Polls still read the store every 8 s, but they update only History and the banner at the top, which now says what is waiting, e.g. `Viewing v583 (older) · Latest is v584 · 1 new question · 1 card changed — back to latest`, or `1 new question — show` on the same version. The cards, the document and typed text change only when the reviewer taps it, picks a version, opens another tab, sends, or acts on a card (then only that card changes). Plans no longer switches to a new revision by itself. Text typed on a card that the new version withdrew stays on that card in its section instead of opening Earlier feedback. Before, on a copy of FLD, a new version that withdrew the card being answered turned it into text and took its document card away within one poll; with the box focused nothing showed at all, not even the banner, until focus left.
- A confirmed post no longer rereads the whole store (agent-annotate-kbv): the server's answer replaces the pending comment or reply, with one render instead of three. On a copy of FLD (desktop Chrome), main-thread time in the second after a comment's answer: 542 ms → 312 ms. A poll that brings an agent change no longer writes out the store twice and renders everything: 369 ms → 72 ms.
- Drafts stay with the document they were typed in (agent-annotate-hnc). Text typed while another plan was loading, or in a plan that was then withdrawn, was saved under the other plan, so it showed on the wrong plan and was missing where it was typed. Each document's drafts now keep the key they were loaded from, typing goes to the drafts of the boxes on screen, and switching plans keeps the boxes on screen untouched until the next plan shows.
- Library: Restore over unsaved edits asks first, the same confirm the page uses before deleting unsent work; Cancel keeps the edits (agent-annotate-b0f). A comment started on a selected phrase keeps its quote after a reload or a switch to another item, and Save posts it with the quote.
- Tests: the ticket-link and two-tab draft checks no longer time out under load (agent-annotate-srw). The cause was in headless Chrome, not the Send dialog: once another tab is in front, Chrome holds every answer the tab behind it owes Playwright (the mouse-up ack, hit-target check, evaluate) until that tab's own next timer, 0.2 s to over 30 s. The link tests still check the link is clickable and takes focus, then click it from a timer inside the page so no call waits on the tab behind the new one, and they still require the new tab to open on the ticket with the draft kept. The two-tab test reads from the first tab after bringing it to the front.
- Library: keys typed while a Save is answering all land (Chang, "my comments go away"). The answer rebuilt the editor mid-word, so the rest of the typing went nowhere ("Saved text. Typed "); the editor now stays mounted and only moves its saved point.
- A pick the reviewer made and has not sent stays on its card and goes with Send when the agent resolves that card; resolve no longer clears the pick's pending flag, and Send, the rail, Findings and the section counts treat it as ready.
- A carried card the agent re-asks with a changed question keeps the reviewer's unsent pick as the current answer instead of filing it in the card's history; a sent answer still moves to history as before.

## 2.28.0

- Images (Chang, 2026-10-31): every image shows a small id, e.g. `IMG F665`: the first hex of the image file's sha256, the same hash a staged asset's name starts with (`assets/f665a6bf0296-flow.png`), so it stays the same while the image does. Publish writes it as `data-img`; older versions read it from the file name. Next to the id, a magnifier button group (25% 50% 75% 100%) at the image's bottom edge opens the image at exactly that share of its real pixels (one image pixel per screen point at 100%), from the original file when the 1,200 px preview lacks the pixels, scrolling when it is bigger than the screen; the same choices switch scale there, and ✕ or Esc returns to the same place. A tap on the image there comments on that spot through the normal composer; the comment stores `target.image`, `image_src` and the point, and its pin shows there and on the page image. A tap on an image in the page still comments, as before. The rail card and composer show the id; the `annotate inbox` line and round answers show it with the image path, e.g. `IMG F665 (assets/f665a6bf0296-flow.png)`.

- Simplification step 4: one question card. The document's cards are now built by the rail's builder (shell.js `renderDecisionBlock`, handed to adapter.js through `AnnotateDocs.stripCard`), with the same actions, drafts and notes code; each place keeps its own look. The document's own card builder, its decision posting and the four messages that synced the two copies are gone. Before/after shots on a copy of FLD match pixel for pixel in the rail and the document (iPad and desktop). A failed send now stays shown on the card until the next try.

- Lighter page load (Chang, card #11, 2026-10-31), measured on a copy of FLD:
  - History is built when you open it, not while it is hidden. On load the page fetches only the latest round, which the header and Send read: 4 KB instead of 351 KB (`/api/history?latest=1`). The full list loads when History opens, about 0.2 s the first time. The shell starts with 902 nodes instead of 1,210 (iPad).
  - Evidence inside document strips is built when "Evidence (n)" is opened. An open Evidence stays open and built when a poll redraws the strips. The document starts with 944 nodes instead of 1,079.
  - The Roboto fonts are WOFF2, converted once and losslessly from the bundled TTFs, which are no longer shipped: 478 KB instead of 1,019 KB. The document frame uses the same font URL as the shell and reads it from the browser cache.
- Send review reads as one list (Chang, 2026-10-31): one line says what goes to the agent, General feedback is an open box at the top (no button), Verdicts and Open comments are now Answers and Comments with each answer in full under its question, the undecided warning is a quiet line just above Not in this Send, and Not in this Send is newest first (by when it was sent or answered, else card number). Review and Plans tabs, Open Plans, Change in place, Discard, Back and Send are unchanged; Discard is muted instead of red.
- Simplification step 5: remove the downloaded-page offline interface and Export feedback. Review, Plans and archive documents keep the server-extracted wrapper; the shared shell supplies all live controls.

- Simplification step 3: remove unused v1 comment-store readers, the migrate command, single-file server mode and the temporary 2.26 identity bridge. Existing v2 page data and baked-document rendering remain supported.

- Simplification step 2: remove old-server browser fallbacks, unreachable Send now controls and unused inline-card state. A failed decision request keeps its draft without retrying through reply/status/push routes.

- Send review: "Not in this Send" starts collapsed and builds its rows only when opened (Chang, 2026-10-31). The header shows the count and how many are not answered, e.g. `Not in this Send 417 · 6 not answered`. On FLD, opening Send went from 3,775 nodes in 55 ms to 27 nodes in 31 ms.
- Answer later (Chang, 2026-10-31): every unanswered question has an Answer later button under its options. One tap moves it into an Answer later section at the top of the rail, collapsed, with a grey count; it no longer counts in Needs you or "decided". The card stays a full card there and in the document, with Back to Needs you in the same slot. Answering it takes it out. The page remembers it on the server, so it shows the same on every device. Agents never track it: it is not undecided in inbox, hooks, round summaries or Send, and a new version never withdraws it.
- Plans opens on an index (Chang, cards #8 and #9, 2026-10-31): Tracking pinned at the top, Unsorted next, then one collapsible section per topic with its plans (tagged Approved or Reference) and its Decisions folded with a count, plus a search box. Hidden items and archive pages stay out; the dropdown stays as the quick way to any plan, and an open plan has "‹ All plans". Annotate files every item by fixed keyword rules (`plan-topics.json`), never an agent; a page without a topic list starts from its own titles. Move to… pins an item and remembers its lead words as a rule for the same kind of item; topics can be renamed or merged. A section's rows are built only when it opens.
- Long pages stay light, by fixed rules applied at every publish with no agent step (Chang, v27 cards #3 and #4):
  - Light screenshots: each screenshot over 1,200 px or 300 KB shows a reduced preview (`assets/preview/`, made once per image with macOS `sips`; the original elsewhere), loaded as you scroll to it. **⤢ Full size** opens the original. On a copy of FLD v536 the first screen loads 0.7 MB of images instead of 43.9 MB, and the whole page 16 MB instead of 44 MB. In iPad WebKit all 228 load, none broken.
  - Earlier updates: finished topics fold into one bar at the bottom. A finished topic is a `##` section with no unanswered question, no open comment and no open card citing it, unchanged since the last version. Its content and screenshots load only when opened, or when a jump lands in it.
  - Archive pages: over 40 sections or 60 screenshots, every finished topic moves to a dated archive page, listed under Open project with its size. Its dates run from the earliest to the latest day its topics' current content first went live (the publisher's local day), read once from earlier versions. Its name cuts long topic titles at a word. Republishing a full page.md leaves archived topics out; a topic that changed or reopened comes back to the page. Open questions never move, and answered cards stay answered.
  - History lists the latest 20 versions, with Show 20 earlier.

## 2.27.9

- Changing an answer offers every way to answer again, Answer in words and the note box included (Chang, 2026-10-31). The note it had, plus anything typed, goes with the new answer.
- Faster long pages, measured on a copy of FLD (1,418 comments, 535 versions):
  - Opening History went from a 1.4 s freeze to none. Each version's counts used to scan every comment twice.
  - Tapping a card went from 1.85 s to 0.26 s, and opening Earlier feedback from 1.85 s to under 0.1 s. Comment lookups copied the whole store per card, and the "Show more" check forced a layout per card.
  - `current.meta.json` no longer stores per-section content hashes that nothing reads. They were 3 of FLD's 3.5 MB, re-read by every poll. Old ones are dropped on the next write, as are the matching ones in `seen.json`.
  - `GET /api/comments` keeps the shared store cache.
- On iPad, a tap on a choice or card no longer needs a second tap. A tap also fires a mouse hover, and the page's hover highlight made iOS treat the tap as a hover and drop the click; that highlight was also the shift you saw. Hover feedback now reacts to a mouse only (document highlights, rail card hover, Library marks, diagram nodes).
- Publishing to a page whose recorded owner process has ended claims it for the publishing session, so the next Send reaches a live owner. Automatic takeover requires a PID that no longer exists or a different process start time for a reused PID, plus a captured publisher target. Missing owner metadata, disconnected terminals and unverifiable process state preserve the owner and the canonical page scope.

## 2.27.8

agent-annotate-hl3: on the Multi-Mac page, a 5,063 px command ran off the right edge of its 1,193 px block and had to be selected by hand.

- Code and terminal blocks wrap long lines at every width and have a copy button in the top-right corner. It appears on hover or keyboard focus, is always shown on touch screens, and shows a check and "Copied" for 2 s. If the Clipboard API is unavailable, copying falls back to selecting the text.
- Jumping to a card or evidence scrolls only the document. `scrollIntoView` also scrolled the shell's page whenever it could overflow. The shell uses `100dvh` and `overscroll-behavior: none`, so the header stays put on phones and during trackpad overscroll.
- The shell's page scrolls back to the top on its own whenever the browser scrolls it, unless the keyboard is open. On iPad Chrome the header and Send had gone with no way to scroll back to them.
- Text typed on a question that the agent then answers, withdraws or resolves is no longer lost. Its box disappeared once the reviewer tapped away. The card now keeps the text with a note, and Send posts it as a reply on that card.
- Your own comments have Edit in their ⋯ menu. A saved edit goes to the agent with the next Send, and a closed comment re-opens.
- An answered question card, in the document and in the rail, shows **Your choice** and **Your notes**, then an **Add a note** box. Before, a second worded answer replaced the first and only the last was sent; on FLD #2659 and #2671 the orchestrator never got the first.
  - Adding a note never replaces another. Each note shows Pending or Sent and can be edited; a note that hasn't been sent can also be deleted.
  - Change (Choose, if there is no choice yet) shows the options alone. Your notes stay, and the note that went with the old choice goes with the new one.
  - Cancel and Save sit side by side, and Cancel no longer wraps onto its own line.
- A Send carries every note added or edited on a card since the card was last sent. A round's answer text gains the notes, plus a `notes` list. A pushed card sends all its unsent notes, not just the latest reply.
  - New reviewer replies carry `sent_at`, which is `null` until a Send delivers them.
  - `PUT /api/comments/<id>/replies/<i>` (with `ts`) lets the author edit a note, which is then sent again. `DELETE` lets the author remove a note until it is sent (409 after).
- A deferred answer (one waiting for Send) no longer marks its card as sent. Before, re-saving an answer made earlier notes look sent, and the round skipped them.
- Your comments and answers show Pending until Send and Sent after it.
- An unsent comment of yours has Delete in its ⋯ menu, after a confirm. The new `DELETE /api/comments/<id>` route refuses other people's comments (403). It also refuses comments that were sent, answered, replied to or carry a question (409); those are archived as before. Agents never saw the deleted comment, since only a Send reaches them.
- A reviewer's text edit clears `flagged_for_session`, so the next Send carries it even when it lands within the same second as the last.
- The Send summary is up to 960 px wide and fits the visible screen on iPad (`100dvh`).

## 2.27.7

- Brings back the server half of 2.27.4 (PR #52), which the 2.27.4 revert removed although only the page half caused the jumping. `/api/history` is cached by the files it reads and rebuilt outside the lock that comment posts need. On the M5 under heavy load it took 7.1 s and held posts behind it. On a copy of FLD: history 0.32 s → 0.002 s; a post made while history builds 0.33 s → 0.045 s. No page code changes; in an Orca tab, 17 polls with 5 new comments left the scroll position where it was.

## 2.27.6

agent-annotate-awf: Plans held every answer the reviewer gave (84 on FLD, from "Which chapter hosted the mixer?" to three rally-email versions) ahead of the plans he asked for, and opened on the latest one-off answer.

- Plans has sections, in this order: Tracking (what the reviewer asked to keep current), Approved plans, Agent reference. Titles sort A–Z within each, and Plans opens on the first tracking plan. `annotate plan SLUG ID --from plan.md --section tracking|approved|reference` sets a plan's section; a plan without one is agent reference.
- A reviewer's answer is filed into Plans only when its card says `catalog: true` (it approves a plan or design), then under Approved plans. Other answers stay in Review history. `plans backfill` follows the same rule.
- `annotate plans section PROJECT/SLUG tracking|approved|reference|hidden [PLAN_ID ...] [--decisions] [--apply]` (operator): a dry run by default; `--apply` keeps a backup for `annotate plans restore`. Hidden plans leave the picker; the plan, its history and its decisions stay, and a link still opens it.

## 2.27.5

- A question that cites a `###` heading renders after that subsection's content (up to the next heading of its level), not between the heading and the pictures it asks about. On FLD v238, card 2492 sat above both screenshots it referred to.
- Reverts 2.27.4 (PRs #52 and #53); the code is identical to 2.27.3. On the reviewer's live FLD page it made the page jump back to the top while scrolling, and new feedback requests still did not appear without a reload. Both Macs went back to the 2.27.3 release on 2026-10-23. The live-update problem stays open (agent-annotate-dw4) and needs a simpler fix tested in Orca's own browser.

## 2.27.4

agent-annotate-dw4, server half (PR #52): `/api/history` rebuilt everything (~300 ms on FLD) on every request, even unchanged ones, while holding the store lock that comment posts need. It is now cached by the identities of the store, rounds and bus (reusing an unchanged bus prefix), rebuilt outside the lock from one consistent snapshot, and answers 304 when unchanged: unchanged p95 297 → 2 ms; a comment posted during it p95 264 → 50 ms. CLI writes (ask, resolve, withdraw, new, publish) change every polled ETag, so an open page sees them at its next poll.

agent-annotate-dw4 (browser half): an open page did not show new feedback requests until it was reloaded, and a post took seconds to settle. On a copy of FLD: a new agent card shows within 8 s on an idle page (was up to 30 s, never while a box kept focus) and the page moves to a new version; a post settles in 77 ms (was 608 ms) with no long tasks (was ~0.9 s). `docs/performance/dw4/client.md`.

- Review follows the agent: a reviewer on the latest version moves to a newer one at the first poll after it is published, and the document reloads when the agent republishes the version on screen. While a draft is open (the composer, a box with focus, the Send summary) the page stays, the new cards still show in the rail, and the banner offers the new version ("… new from the agent — open vN · your draft stays"); the move happens at the first poll after the draft closes. A reviewer who opened an older version (History, a link, Back) stays on it.
- A box that keeps focus no longer holds new cards back: a poll's render waits only while the reviewer is typing (a key in the last 1.5 s, or an input method composing) and runs by itself once they pause, with the box's text, focus, caret and place on screen kept.
- The store and the version list are checked every 8 s even on an idle page (two empty 304s); the other reads keep the 15 s / 30 s idle backoff. What the agent asks or publishes shows within 8 s.
- A post (comment, reply, answer) settles from the server's own answer: the card is drawn again in place, with no re-read of the store and no full render. A poll that already drew the comment while it was Sending… no longer leaves it twice. History counts each version in one pass over the store (it walked every comment once per version: 0.7 s a render on FLD).

## 2.27.3

agent-annotate-v9o follow-up (PR #50). `current.meta.json` (937 KB on FLD) and every other polled route now answer 304 with an empty body when unchanged: private strong ETags over the exact response, `Cache-Control: no-cache`. On a copy of FLD, idle poll bodies went from 244 KB/min to 0 and server CPU from 0.35 to 0.24 s/min. (2.27.2's "4.6 KB/min" left this file out.)

- Every writer of comments.json replaces it atomically under the shared store lock: legacy migration no longer overwrites in place, a new page's first store appears complete, and offline close takes the server's store lock.

## 2.27.2

agent-annotate-v9o: the page was slow on heavy pages (FLD: 6.4 MB store, 265 versions) and lost typed comments. On a copy of FLD, Post-to-shown went from 1,765 ms to 27 ms; idle traffic from 76.5 to 4.6 KB/min; server CPU from 8.25 to 0.23 s/min; server memory from 1.5 GB to 235 MB settled.

- Server: `/api/categories` and plans reuse one store snapshot instead of reparsing the whole comments.json per plan while holding the comment lock (on FLD it held the lock ~1.3 s every poll, so posts waited 1-2 s). Writes are compact JSON. The six poll endpoints answer 304 with an empty body when unchanged (strong ETags); `comments.json?view=poll` omits carry history. At most four store representations are cached, keyed by file identity. Vote-time image evidence still hashes the actual bytes. Every subprocess the server starts runs from the home directory.

- The comment composer (a click or a selection in the document) keeps its text as a draft with where it goes: another click in the document, a re-render, a new version, a server restart or a reload no longer empties it, and after a reload it opens again. × and Esc keep the text; Cancel discards it; a failed Save reopens it with the text and the error.
- Every draft is saved on each keystroke (was 400 ms after the last one). General feedback is one draft per document (was per version, so a reload onto a new version showed an empty box). A rail card holding a typed reply or comment stays open with its box, and its section opens, even after the agent answers or resolves it. The body strip's comment box is cleared only once its answer posted, and keeps its caret across rebuilds. Plans no longer switch to a new revision under a box being typed in or an open composer; the "Latest is …" banner offers it.
- Comments, replies and answers show the moment they are posted (marked Sending…) and stay on screen if a store read lands before the server answers. The box is free at once for the next one; a failure takes the post back out and puts its text back in its box, ahead of anything typed since, with the error. When the answer was lost on the way back but the server has the post, it is not posted again; a reload mid-post gives back only text the server does not have.
- Two tabs on one page no longer erase each other's drafts (rail, Findings, Library): each write changes only its own entry. Text typed into a Findings or Library comment box, or the Library editor, while a save is on its way is kept. Library's copy check no longer rebuilds the editor under the link box.
- Polling sends `If-None-Match` with the last ETag and keeps its data on a 304; a poll where nothing changed does no rendering. After a quiet minute it polls every 15 s, after two every 30 s; any key, click or return to the tab brings back 8 s. The store is read as `comments.json?view=poll` (no carry history; older servers ignore the query).

## 2.27.1

#38 and #39 on the agent-annotate page.

- The rail stays at every width. It sits beside the document from 1024px (was 1160px); narrower, it opens over the document only while open, as a right-side modal dialog (focus moves in, Tab stays inside, Escape closes and returns focus), full width under 600px, with a 44px Close button. Closed, an edge strip at every width keeps the expand toggle and Feedback/Documents/History buttons with the tabs' counts. The bottom sheet and the floating chat icon are gone.
- Standing rule (#38 on the agent-annotate page): with the rail closed, nothing scrolls sideways at any width; tables wrap with whole words; a table scrolls inside itself only when a single word or image cannot fit. Tables lose their 1000px and per-cell minimum widths; the edge fade and the "Scroll sideways" hint appear only on a table that actually overflows.

## 2.27.0

The reviewer's 2026-10-20 rail feedback (#34, #36, #37 on the agent-annotate page; the rail-at-every-width change, #35, is held for a revision).

- One name per page. Each page stores its name in `current.meta.json` (`name`), set on first publish from the document title or `new/publish --title`, and never renamed by a later version's title. The header, rail, `workspace`, session-start line, notices, MCP, fleet and reports use it; slugs appear only in URLs, paths and JSON identities. The header still names the project (`project.json` title) when set. Operator `annotate names --from FILE [--dry-run|--apply]` migrates existing pages with backups. Convention: `docs/page-names.md`.
- One list of the project's other pages: the rail's Documents tab lists each page once by name, declared exceptions with their reason, then links modules. The header's Linked pages tab and view are gone; `#view=linked` opens Review with the rail on Documents. Signed-out viewers never receive other pages' review keys.
- Operator `annotate plans backfill [--dry-run|--apply]` and `plans restore` link or file reviewer approvals made before 2.26.4 into Plans: only browser votes sent in a round (round snapshot or the bus's `round_submitted`) whose exact card is recoverable; everything else is listed as a conflict. Dry run writes nothing; apply keeps byte-exact backups and is idempotent. `docs/plans-backfill.md`.
- History rail: versions and sent rounds are one list, newest first. Each version's chevron opens what was sent on it (each round's result and its lines) and what the agent did in response (the next version it published, the comments it resolved or addressed); the version on screen starts open and each version's open state is remembered for the page. A round with no recorded version sits under the version current at its time. The separate Sent rounds section is gone; the header's last-send line stays.
- History review fixes: "what the agent did" is the first version published after the round (not just the next one in the list), and republished versions are placed by publish time; Library or Findings alone shows that tab's sent lines under the Review version they were sent on; a Send's receipt line for Plans names its plan (`doc: plan:<id>`), so it lists under that plan only, and open state is kept per plan; only the focused version's chevron is in the Tab order.

## 2.26.5

Decision #33 on the agent-annotate page.

- History rail: the whole Sent rounds section folds and unfolds as one unit, folded by default, with the number of rounds in its summary; each round keeps its own disclosure. Each round's line starts with the page version it was sent on (e.g. `v13 · Feedback saved (1) · Oct 16, 09:26 PM`); a round with no recorded version shows as before.

## 2.26.4

Decision #26 on the agent-annotate page: answering a card files it into Plans.

- Reviewer Send now and review rounds file accepted cards and selected options into Plans with frozen evidence, current/superseded history, and retry-safe decision identities. Accept/select POSTs persist their evidence and verified cited images before Send, so restarts and view eviction preserve drafts; Review keeps original image URLs and its existing on-disk fingerprint cache. Later corrections become current, duplicate immediate accepts are idempotent, carried/re-asked cards retain lineage, and incomplete evidence never blocks a vote. Agent and legacy votes are excluded, and Plans shows the chosen option with a local decided time.

## 2.26.3

- History rail: each tab's own history (Review versions, Plans revisions, the Library item, the finding) comes first, and each section collapses with the same disclosure as a sent round, open by default.

## 2.26.2

Decision #25 on the agent-annotate page: find page servers without lsof.

- Identify page servers through an explicit localhost capabilities probe and corroborate their PID, page directory, port and mount with `ps` before stopping them; process identity stays out of browser capabilities. A one-release bridge accepts legacy capabilities only with a single exact process match, allowing existing pages to restart onto this release. Allocate free ports by binding the server's address and poll capabilities on restart; routine commands no longer invoke or require `lsof`, so unrelated hung SMB mounts cannot delay page operations. Unknown occupants fail closed, and stale registry PIDs are never signalled.
- Start human-readable dry-run receipts with `dry run:` and describe the planned change, including archive, unarchive and question withdrawal. `withdraw --dry-run` previews without writing; JSON output keeps its structured dry-run flag.

## 2.26.1

Fixes from the reviewer's 2.26.0 check (#23 on the agent-annotate page), plus embedded page HTML.

- Render page-owned HTML/HTM assets inline in an opaque script-enabled sandbox, so embedded plans work without access to page cookies, APIs or top navigation. Reviewer sign-in also issues an HttpOnly, Secure, SameSite=None cookie scoped to the page's assets path, accepted only for inert image/video GET/HEAD; anonymous HTTPS assets remain private. Serve WebM/MP4 assets inline with video MIME types and no CORS; the sandbox cannot read JSON, which remains an authenticated download. Proof uploads and other non-inert assets still download; nosniff and content-hash/ETag caching remain intact, with media caches varying by session cookie and fetch mode.
- Header items never overlap, clip or squeeze from 390 to 2560px, with the rail open or closed and at every text size. Tabs keep their width and share one baseline with their counts (the Beads count is an xs badge like the others); the send note gives way first, then tabs that still do not fit fold into the tab menu. The header grows with Aa, and on a phone the title and the menu label ellipsize before anything leaves the header.
- The header's "x of n decided" counts exactly the rail's Needs you set plus what the reviewer has answered there and not yet sent. A card answered in an earlier round and waiting on the agent is no longer counted ("1 of 2 decided" with one card in Needs you).
- `inbox --unread` labels a deferred verdict "(unsent)" only while its card is still waiting for Send; after the round is submitted the same event is shown without the label.
- Skill step 3 and the page-format reference: put the sections that carry open questions first, completed work and supporting detail after. `new --example` leads with its question.

## 2.26.0

Simplification (decisions #14-#22 on the agent-annotate page): show first, ask at the evidence, keep only live questions.

- Serve validated content-hashed assets and images with immutable caching, revalidate mutable files with strong ETags and 304s, and gzip text responses when accepted. HTTP/1.1 keeps read connections alive with explicit response lengths and bounded idle time; upload sandbox and nosniff headers remain on cached responses.
- Replace agent instructions with a shared seven-step skill and one page-format reference; generate command documentation from the parser. Default help shows page workflow verbs, while `help --all` retains operator and compatibility commands.
- Require valid evidence anchors for every card; add `resolve SLUG N [--note TEXT]` to explicitly close acted-on feedback with current-version defaults.
- Page writes return one linked receipt (`--json` preserves full output); round delivery asks the owner to act from the complete inbox, show results, and withdraw stale questions.
- Extend the isolated benchmark to compare Claude and Codex using different skill texts on the same runtime.
- Add reversible `annotate archive PROJECT/SLUG --why TEXT [--dry-run]` and `unarchive PROJECT/SLUG [--dry-run]`. Archives keep their readable URL and all feedback, refuse writes, and leave inboxes, active counts, workspace candidates, prompt notices and version banners.
- Claiming a workspace carries the previous owner's read position for its page, shared tabs and category inboxes, preserving unread feedback without replaying old rounds.
- Cards, inbox and prompt notices share live decision-state rules across all categories: withdrawn questions are excluded, and saved answers are labelled unsent and excluded from submitted verdict counts.
- Eval reads single-page comments, categories and submitted rounds alongside legacy pages, keeps project identities separate, and reports reviewer correction candidates, stale and rail-only backlog, bulk approvals and visual versions without images. Eval and cost export local JSON and merge compatible exports from other Macs with `--merge FILE`; cost includes agent tokens per closed round.
- Pages show images and a current-vs-proposed block, judged inline without clicking (decision #16). In `new` and `plan` Markdown, `![caption](path)` on its own line renders a captioned figure with a `fig:<caption>` anchor; a ```` ```compare ```` fence of `current: path | caption` / `proposed: path | caption` lines (several pairs make a flow; optional `title:` and `layout: side|stack`) renders one block with a `cmp:<title or section>` anchor, so a card can cite it as evidence and render right after it. Portrait (phone) shots sit side by side, sized so a pair or a flow row fits the viewport height; landscape (desktop) shots stack full width, current above proposed, each labelled. Orientation is read from the PNG, JPEG, GIF or WebP header at build time (standard library only). Local files are copied into the page's `assets/` under a content-hash name and served inert (CSP sandbox, nosniff); a missing file, a URL, a non-image or an image inside a paragraph is refused in one line.
- `annotate finding --proof "current: a.png | caption" --proof "proposed: b.png"` stores the role, caption and size, and Findings shows the pair as the same block. `new --example` includes a compare and a card citing it.
- New Review versions withdraw unanswered agent questions they do not ask again; `annotate withdraw SLUG N --why TEXT` withdraws one directly. History keeps the question and reason, reviewer content stays intact, and publishing no longer requires carry or resolve.
- `new` and `ask` refuse bulk approval questions and cards with no anchor or evidence in the target version before writing anything; there is no card-count cap.
- A project page lists its repositories and folders. Selecting it from another repo or folder adds membership without losing earlier entries; clones, worktrees and nested folders share the page, with the most recently active listed page winning overlaps.
- Claude Code and Codex native SessionStart hooks show one local-only line with the project's full share URL and waiting-review count, and stay silent outside listed projects. `install-skill` registers them; `doctor` checks their registration. Codex requires the normal `/hooks` trust review.
- Passive version notices cover only the session's page and effective provider skill; page banners cover their own runtime. Other projects and installations remain in `doctor --versions`.
- Clicking a question card, its **Open in document** or its evidence goes to it in Review, Plans and Findings. A page without a "Questions" section has no element for a card's own anchor; the jump now lands on the question in the page flow instead of reporting "Location unavailable in this version".
- Every decision card offers **Answer in words** as its last choice again, in the page flow, the rail and Findings; the comment box holds the words.
- `project.board` (url, project id, optional label, prefix, dir) puts the project's board in the header, after the tabs, with its ready count from `GET /api/board` (`bd ready --json`, cached and computed off the request path). Issue ids with the board's prefix link to the issue in the document and the rail. `project.issue_links` accepts any tracker's ids and URLs; the Linear-only checks are gone.

## 2.25.1

- Switching a document's own tab re-places its questions: they render at their evidence in the tab just opened (before, only after the next data refresh).

## 2.25.0

- Each question renders in the page right after its last evidence target (its own card when it has none), replacing the question queue above the page; the rail stays the list of what needs you, in page order. Reload opens the latest version.
- One Send wakes the owner once: the round carries general feedback and other new comments instead of a second push.
- Feedback from earlier versions stays in the rail under a collapsed "Earlier feedback".
- An **Aa** menu scales all text in the shell and the document (90–200%), saved per browser.
- The document fills wide monitors; text and question cards keep the 1080px measure, images and tables use the full width. The frozen copy of `content.css` in published pages no longer overrides the current file.
- Markdown plans are served as content documents, so they follow the light and dark themes.
- Annotate owns colour, type and width in every document: hand-built HTML keeps its layout, but neutral text and surfaces take the theme's, tinted colours map to the theme's state colours, fonts and page-width caps give way, and font sizes follow the text size. SVG keeps its colours; embedded pages are labelled as keeping their own styling.

## 2.24.0

One page per project (#9), a version guard (#10) and page consolidation (#11).

- Keep one project page with Review, Library, Findings, and Plans; record explicitly requested second-page exceptions and list Linked pages. Preserve --standalone as an alias.
- Add finding fixes with proof, independently versioned Markdown/HTML plans, Library metadata and the library alias, findings-set questions, and category filters for CLI/MCP reads.
- Keep the three provider/plugin skills identical and document category authoring, shared Send, proof, and compatibility.
- Replace the 2.21–2.23 front end with the accepted single-page design: project-name header, Review · Library · Findings · Plans · Linked pages tabs, one feedback rail, one History tagged by tab, one Send grouped by tab, stock daisyUI light/dark with lighter dark-mode borders, Roboto and the chosen font sizes, A/F shortcuts. Main's reviewer access, origin boundary, round history and Linear links are kept.
- Library edits use Quill with comments on selected words, History with Restore, alternatives, and a 409 on edits made over a newer revision. Findings show proof and can be reopened. Plans show changes since the previous revision.
- Proof files and assets are served with `Content-Security-Policy: sandbox` and `nosniff`; only images and PDF display inline, other types download, and the CLI accepts an allowlist of proof types.
- Send reports partial failures, keeps failed items pending, and records each round's delivery result.
- `annotate consolidate PROJECT/SLUG --from PROJECT/PAGE:TAB …` merges a project's pages into one new page (one Review document; plans, findings sets and Library items for the rest), keeping every comment, verdict, reply, decision history, number, read state and submitted round. `--dry-run` prints the counts per page and per tab. The old pages are kept, refuse writes, redirect to their tab and show read-only with `?archived=1`.
- A Review version is gated only by Review items, and re-asking a Review card never rewrites a plan card on the same anchor.
- `annotate doctor --versions [--json]` exits 1 when `annotate` on PATH, a skill directory, the Codex plugin or a running page server differs from the installed release, and prints the fix commands without running them. Page servers log the mismatch at start and report it in `/api/capabilities`; the prompt hook and `workspace` show one line per session. Skill install stamps now record the build id.

## 2.23.0

- Rounds restores read-only access to saved documents and immutable submitted answers.
- Verified Linear issue URLs turn ticket references into links across the workspace.
- Dark mode separates sections and rows with theme backgrounds and borders.
- Lightweight PR checks and versioned releases replace duplicate full-suite CI runs.

## 2.22.0

- Feedback opens to unified actionable cards; Progress holds status and reference tabs are read-only.
- Compact headers, panels, popovers and scrollable tables use consistent dark/light themes.
- Copy supports locally bundled WYSIWYG editing, immutable proposals and collapsed history.
- Explicit feedback sends use durable owner delivery; unanswered agent questions and draft rounds are excluded.
- Increased the HTTP request queue for simultaneous theme/editor asset loads.

## 2.21.0

- One canonical project workspace across providers and worktrees; concise progress updates and no-op saves.
- Shared daisyUI dark/light UI, Progress/Feedback tabs, short supporting tabs, accessible named owner, editable decision explanations.
- Default Tailscale Funnel with private external review links and Copy link; scoped route migration and cleanup.
- Submitted-round-only notifications, stable cross-provider decisions and reviewer identity, complete packaged skill references.


The entries from v2.19 down are the live skill directory's history, carried
into the repo unchanged. The package release below is the first one cut from
this repository.

## v2.20.4 Review reliability and request boundaries (unreleased)

- Project information uses a compact native disclosure inside the document,
  scrolling away with content. The redundant header Project toggle is removed.
  Expansion preferences and pins remain correct across versions and srcdoc.
- Generated and legacy managed pages retain a visible title; the shell title
  follows the selected version. Tables preserve words and scroll when needed.
  Decision numbers remain stable across live, archived and resolved history,
  including the CLI's real store loader.
- Iframe messages check both sender origin and window, with exact target
  origins for regular and nested srcdoc pages. Foreign navigation cannot receive
  review commands or inject feedback.
- Server requests enforce recorded hosts, origins and mount boundaries;
  human reviewer identity comes from a declared loopback reviewer or trusted
  proxy. Arbitrary email headers no longer establish a reviewer. Version and
  legacy comment paths stay within their artifact root, while safe legacy
  basenames with spaces and Unicode remain supported.
- Internal state, hidden files and backups are excluded from static serving.
  JSON/settings writes preserve permissions and avoid predictable temp paths.
  Mounted roots redirect to their directory URL without losing query state.
- Runtime updates leave user-managed skills alone. The Codex MCP plugin uses
  the installed CLI instead of independently launching moving Git main.
  Installation, reviewer identity and component removal are documented.
- CI no longer persists checkout credentials; benchmark archive extraction
  fails closed if safe tarfile filters are unavailable.
- Reconstructed anchor metadata retains script-end escaping; authenticated
  Cloudflare API calls refuse redirects and create private, distinct backups.
  The development lock updates cryptography and PyJWT past the reviewed
  advisories without changing the installed MCP SDK version.

## v2.20.3 Fleet runtime and delivery observations (2026-09-29)

- Fleet snapshots combine local registered pages with an explicit remote page
  inventory. Collection uses bounded read-only requests, verifies TLS, refuses
  redirects, and exports only runtime, capability, owner-presence and latest
  delivery observations. Missing observations remain unknown.
- Existing weekly reports include enrolled fleet coverage without a model run,
  new service, reviewer text, or owner-session identifiers. Inventory labels and
  owner metadata are explicitly distinguished from attested host/live ownership.

## v2.20.2 Progress-page feedback store initialization (2026-09-29)

- Generated pages initialize a valid empty feedback store. Progress and weekly
  pages with no decisions can publish their next version without requiring an
  intervening browser write. Existing feedback is preserved exactly, including
  damaged stores that still need explicit recovery.

## v2.20.1 Weekly report publishing and capability preservation (2026-09-29)

- Owner status uses captured process identity when available, avoiding false
  inactive labels when a live session ID is absent from process arguments.
- MCP server construction supports both the 1.x FastMCP and 2.x MCPServer
  SDK entry points, with schema-generation checks.
- Staged updates preserve an installed MCP capability at its existing SDK
  version and validate server construction, rather than silently dropping it.
- Weekly reports reuse the standard complete publish options, fixing first
  publication on a configured transport. Existing report verification uses the
  same options and keeps ownership unchanged.

## v2.20.0 Managed progress and completed-round delivery (2026-09-29)

- Automatic Orca owner prompts for completed feedback rounds, with durable
  delivery IDs, current-owner validation, duplicate suppression, visible delivery
  states and separate owner acknowledgment. No agent-owned monitor is required.
- Persistent project links, progress and notes; native collapsible modules and
  author-written details fences. Shared content styles update generated versions
  at serve time; custom content remains an extension.
- Choice-authoring warnings and legacy custom-string options that render as
  actual controls. Keyboard-operable version navigation.
- Hidden tabs stop polling; visible refreshes cannot overlap. Conditional store
  and metadata responses avoid downloading unchanged history. Asset keys derive
  from content hashes, not install timestamps.
- Checksum-verified stable-release staging, owner-preserving activation and
  rollback, build/asset identity, and conflict-aware generated-skill refresh.
  Per-machine automatic checks are opt-in; prototype forks are not overwritten.
- Local weekly usage pages without a model run, including submission/delivery/
  acknowledgment metrics, failures, card quality and existing transcript cost.

## Earlier unreleased changes carried into 2.20.0

- **Routes follow a machine rename in both directions.** `revive` (every
  60 s under launchd) and `publish` on a live page re-run the route when the
  page's tailnet name differs from the machine's current one, without
  restarting the server. On 2026-09-27 the Mac went macbook-pro, m1max and
  back within hours, and each page kept whichever name it had.

- **A new version records where earlier items went; no resolve or carry
  calls.** `publish-version` (and `new --version vN --publish`) carries an
  earlier open item onto the new card with the same number, and resolves it
  at the first element that names it as `#N`. Only an item the new version
  never names still blocks. The bench caught agents resolving before v2
  existed and then hitting the publish gate. Benchmark, round-2, 6 runs a
  side, opus/medium: annotate failures median 1 to 0, turns 11 to 9, output
  tokens -13%, cost -11%, outcome 6/6 (main 5/6, one harness crash).

- **Before/after bench.** `scripts/bench.py` runs real `claude -p` sessions
  against main and a candidate build, each in a throwaway sandbox with its own
  state, bus, config, hook and skill, and prints tokens, cost, time, turns,
  annotate calls and failures, and outcome checks side by side. Agent-facing
  changes (skill text, CLI output, markdown format, gates) are gated on it.
  Scenarios `v1-page` and `round-2`; fixtures in `bench/`, not the package.
- **One card, with its context inside it.** The rail card and the body strip
  share one layout: `#N` and the prompt, the context in full (the "Why /
  details" disclosure hid it on 94% of cards), a "Recommended: <option>" line,
  a quoted excerpt of the first evidence anchor read from the page, the
  options as full-width rows with their consequence under the label and
  nothing preselected, then a collapsed "Evidence (n)" whose items preview
  their target in the card; "Go to" leaves a "Back to #N" marker on the target
  that returns to the card. In a generated page the strip replaces the baked
  question card instead of rendering under it, so a question appears once in
  the body; the baked card stays as the no-JavaScript fallback. Verdicts,
  rounds, Answer in words, notes and Request changes are unchanged.

- **Unchanged sections fold on v2+.** `new` compares each `##` section with
  the same section of the previous version and stamps the identical ones
  `data-unchanged-since`; the page opens them folded behind "Unchanged since
  vN — show". A section holding an open card or its evidence stays open, and a
  jump into a folded section opens it. No authoring change and no agent cost.


- **A broken Cloudflare route no longer withholds a working page.** With
  the tailnet URL primary, a failed `public` stage prints a one-line WARN and
  the URL; only `origin` and `tailscale` failures print NOT PUBLISHED.
- **One URL per page: Tailscale.** `publish` prints the tailnet URL as `URL:`
  and nothing else to choose from; 26 of 30 sessions had been handing over the
  Cloudflare URL because it was the only `URL:` line. `--public` (also on `new
  --publish`) adds the Cloudflare route for a reviewer outside the tailnet and
  prints it as `Public URL:`. Pages that already had a route keep it through
  publish and revive. The success output drops pid, port, transport, slug dir,
  bus and state paths; `status` has them.

- **Fewer failed rounds, less output.** Measured over 60 days of transcripts,
  62% of recent page rounds hit a gate error. `resolve`, `carry` and
  `addressed` print one line instead of the whole comment (about 530 tokens
  each; `--json` keeps it). A miss on the target anchor names the closest
  anchors in that version, or says the version has not been generated yet.
  Addressing or carrying an item the reviewer already confirmed is a no-op,
  not an error. A slug registered under two projects resolves to the one this
  session owns, or the only live one. `inbox` leaves out this session's own
  echo (cards it posed, items it resolved, its publishes) and prints a
  reviewer's answer whole; `--json` events carry `decision_text`.

- **`annotate cost` measures what agents spend on annotate, and prices a
  change before it ships.** A read-only scan of Claude transcripts (Codex
  with `--codex`) turns every annotate call and skill/reference read into a
  row: result tokens, the issuing turn's output tokens (read once per
  message id), CLI seconds, failure reason and the retry that followed. The
  report shows calls, failure rate, tokens and round medians per week (or
  per release, or between given dates) and per subcommand. `--estimate
  model.json` replays those past rows with smaller results or fixed
  failures and prints before and after totals.

- **Pages come back by themselves after a reboot or crash.** `annotate
  revive` restarts every registered page whose server is gone, on its recorded
  port, re-runs its route and keeps its owner (`publish` would have made the
  caller the owner). `annotate revive --install` runs it from launchd at login
  and every 60 seconds. A dead page's port stays reserved: `publish` no longer
  hands it to a new page.
- **Tailscale routes follow a machine rename.** The transport reads the live
  tailnet name and ignores serve entries keyed on an old one.

- **The page body and the rail always agree about a question.** Question
  cards are baked into the page when a version is generated. They kept reading
  "Answer it on the card" after the rail had moved the item to Addressed or
  Done. The shell now sends each card's live status, computed by the same
  `statusLabel()` the rail uses. The adapter stamps it on the baked card as
  the same label, dims cards that no longer need the reviewer, and hides
  their "Answer it" prompt. The skills say page text names items only as
  `#N` and never restates their status.
- **One number per item; answered and withdrawn items leave "Needs my
  review".** Chang, 2026-09-23 (the fourth report): one item showed as `#19`,
  `v5` and `d:q19` at once, and a card he had replied to still asked for his
  review.
  - The rail and the pin popover show only `#N`. The version chip and raw
    anchor ids are gone, and so is a legacy `Q10` prompt prefix that repeats
    its own number.
  - A reviewer's reply on an unanswered card now counts as the answer. It is
    stored as the `comment` verdict with `via: "reply"`, so the page, the
    hook, `cards` and round `undecided_ids` all agree.
  - `addressed_by_agent` now means done, not "needs my review". A card the
    agent addressed or withdrew without a verdict drops its buttons and is not
    undecided anywhere. A reviewer reply reopens it.
  - Needs a page-server restart.
- **A retired or unpublished page no longer notifies every session.** Retiring
  moves a page's row out of `state/<project>.json` and leaves its bus in place.
  The hook then found a bus with no owner on record and announced its whole
  backlog to every session that had never read it: retiring 14 pages on
  2026-09-23 sent old verdicts from la-plastic-email-tactics and
  windmill-runbook into an unrelated session. A bus with no registry row is now
  skipped (`ANNOTATE_HOOK_ALL=1` still shows it).
- **Section comments work over the tailnet address.** A page opened at its
  `*.ts.net` URL had no reviewer identity, and the shell refuses to open the
  comment composer without one, so a reviewer on that URL could answer cards
  but could not comment on any section. Every reviewer event on
  windmill-cheerticketing-plan-20260922 had been recorded as `anonymous`. The
  server now accepts the `Tailscale-User-Login` / `Tailscale-User-Name` headers
  that `tailscale serve` sets. It does so only on a loopback peer with a
  `*.ts.net` Host, and never on a request carrying Cloudflare headers, because
  the tunnel connector is itself a tailnet node. `tailscale serve` replaces a
  client-forged header with the real login, which was checked live. Cloudflare
  Access identity still wins when both are present. Needs a page-server restart.
- **A carried card asked a new question goes back to the reviewer.** When
  `ask` changes the question on a card that was carried into a newer version
  after it was answered, the old verdict moves to `decision_history`. The card
  reopens, gets a `reposed_at` stamp, and shows under "Needs my review" again.
  Before this, an Answer-in-words that asked "which session is that?" kept the
  re-asked card under "Waiting on agent", where the reviewer would never look.
  Re-running `ask` with the same question, or rewording a card inside the
  version where it was answered, still keeps the verdict. Needs a page-server
  restart.
- **Review rounds are one ordered, cumulative plan instead of another chat
  transcript.** Later-version sources now declare `full_plan: true` and
  `other_files_required`; the page renders that scope and warns when most prior
  sections disappear. Every response card has one stable integer `number`,
  lives in the final `Questions for Chang` section, and links back to plan
  evidence; rail, body, pin and CLI use the same `#N` order. Free-text
  **Answer in words** now counts as answered and waits on the agent, while a
  plain reply remains a remark. Generating vN no longer selects it before the
  publication/carry-over gate passes. Generated skills and Chang's global
  instruction make the page replace chat walls of text: chat carries only
  changed/needed/URL.
- **Earlier-round comments cannot remain in limbo.** `publish-version` now
  fails before changing `current.html` when any prior `open` or
  `addressed_by_agent` item lacks an explicit disposition. `annotate resolve`
  records the exact version and anchor where the answer landed; the item stays
  in origin-version history but no longer follows the reviewer as outstanding.
  `annotate carry` moves genuinely open work to a real anchor in the new
  version while preserving origin and carry history. Reviewer replies reopen a
  resolved item. Resolved cards are excluded from CLI/hook card totals, round
  submission and `undecided_ids`. `addressed` can no longer demote
  `user_confirmed` cards.
- **A reviewer can comment on a decision card, and long options fit** (D3).
  Three items from a reviewer's round-1 note on a live page, all in the
  decision surfaces:
  - **`comment` is the free-text answer verdict beside "Request changes".**
    The current UI calls it **💬 Answer in words**; it collapses the card,
    waits on the agent, and is not `undecided`. Plain thread replies remain
    available for remarks that do not answer the question.
  - **Option labels wrap.** A label longer than the rail used to widen the
    flex line to its own min-content width, pushing the button *and* its
    consequence line off the right edge of the screen. Buttons now wrap in the
    rail card and in the body strip, at every width.
  - **Clicking into a card's box goes to its location.** Focus landing in a
    reply, verdict note, "Request changes" or "Comment" box scrolls the
    document to that card's anchor, exactly as clicking the card does, without
    disturbing what is being typed. Every one of those boxes now also survives
    a re-render with its text, its open state and the caret intact.
  - **A custom option id posts the new `select` verdict** (`☑ Selected:
    <label>`) instead of `comment`, since picking one of the card's own
    options is a choice, not a remark. It answers the card and leaves it open.
    Against a server that predates `select`, the chrome posts the pre-D3
    `comment` text.
- **`annotate new <slug-dir> --from page.md` — a page costs one write** (D9).
  A small dependency-free markdown parser turns front matter, `##`/`###`
  headings, paragraphs, bullet and numbered lists, pipe tables, `kpi:` lines,
  fenced code and a ` ```cards ` block into `versions/<vN>.html` from the
  packaged `template.html`, with a `data-anchor-id` on every element and a
  matching `ANCHOR_REGISTRY` (`name`, `grp`, `parent`, `kind`). One run also
  writes `cards.json`, the `current.html` symlink, an idempotent
  `current.meta.json` history entry, `comments.json` and a copy of the source
  at `source/<vN>.md`, then prints the anchor count and the next commands.
  `--publish` and `--ask` run the real `publish` / `ask` code paths, so the
  markdown file to a published page with a posed round is two tool calls
  against a baseline of 6 minutes and 31, a bespoke `build.py` per page (one
  slug had fifteen) and a hand-written `cards.json`.
  - Anchor grammar is generated, not remembered: `s:<section>`,
    `s:<section>:<sub>`, `s:<section>:p<n>` / `li<n>` / `code<n>`,
    `tbl:<section>` with `:col:<header>` and `:row:<first-cell>`,
    `kpi:<label>`, `d:<n>`. Repeated keys dedupe with `-2`, `-3`.
  - A ` ```cards ` entry is rendered as a visible `.card` in the body — title,
    context, one line per option, a "Recommended" badge, impact and blocking
    chips — as well as written to `cards.json`. An entry that names an anchor
    the prose already mints is pinned to that element instead of duplicating
    the id, in either document order.
  - The run fails and writes nothing on duplicate anchor ids, zero anchors, or
    text between `</style>` and the first element — the CSS-outside-`<style>`
    mistake that shipped in nine published versions.
  - `annotate new --example > page.md` prints a document exercising every
    construct (32 anchors, 3 cards). Format reference:
    `references/building-pages.md` §1.
- **`install-skill --provider claude|codex --dest <dir>`** writes a skill
  directory from the package's own skill text, which now ships as package
  data under `src/agent_annotate/skills/`: `SKILL.md` with the invocation
  section rewritten to `annotate <cmd>` plus the `python3 -m
  agent_annotate.cli` fallback, the one set of `references/`, a
  `hooks/check-comment-bus.sh` shim that execs the packaged hook, and the
  Codex agent manifest. Atomic, idempotent, never deletes. The skills-org
  checkout that `~/.claude/skills/annotate` links to becomes a deployment
  regenerated by this command; it no longer holds runtime code.
- **projects.toml options reach the transport.** Every key in a project's
  section other than `transport`, `hostname`, `port_base` and `path_prefix`
  is passed to the transport on publish and unpublish, so a
  `cloudflare_tailscale` section can carry `env_file` and `tunnel_id` where
  the live transport used to hard-code them.

## v2.19.0 The live v2.19 skill as a package (2026-09-18)

Everything the skill-directory install shipped through v2.19 now lives in
`src/agent_annotate/`, alongside what only the repo had: `paths.py`, the MCP
server, the Codex app-server provider and the `doctor`, `sessions`,
`connect`, `disconnect`, `send`, `hook-check` and `mcp` commands.

- **Locations come from `paths.py` and default to the live roots.** The
  registry, cursors, leases, locks and logs sit under
  `~/.claude/annotate-state/state`, buses under `~/.claude/annotate-bus`, the
  hook goes into `~/.claude/settings.json` and the launcher into
  `~/.local/bin/annotate` — exactly where the 18 live slugs are. Override with
  `ANNOTATE_STATE_DIR` (alias `ANNOTATE_STATE_ROOT`), `ANNOTATE_BUS_ROOT`,
  `ANNOTATE_CONFIG_DIR`, `ANNOTATE_DATA_DIR`, `ANNOTATE_PROJECTS_TOML`,
  `ANNOTATE_CLAUDE_SETTINGS`, `ANNOTATE_SHIM_PATH`,
  `ANNOTATE_BUS_ARCHIVE_ROOT` and `ANNOTATE_TRANSCRIPT_GLOB`. `projects.toml`
  is read from `ANNOTATE_CONFIG_DIR` and, until it is moved, from the live
  skill's symlink. Relocating state to platform directories is a future
  migration command, never an install side effect.
- **Invocation.** `annotate` is the package entry point. Every printed
  invocation is `annotate …` only when the name on PATH runs this package (a
  `uv tool install` entry point, or the shim `install-shim` writes), and
  `<python> -m agent_annotate.cli …` otherwise. `publish` writes the shim only
  when the path is empty or holds a stale shim of ours; `install-shim` repoints
  a shim of ours, `--force` overwrites a foreign file, and an entry point is
  never touched. The hook registers as the packaged
  `hooks/check-comment-bus.sh` and recognises an existing registration of the
  skill-directory copy, so it never fires twice per prompt.
- **`--project` names the project.** The live CLI assigned it to the slug.
- **`monitor --provider codex-app-server --session-id <thread>`** delivers
  each `session_push` (now a round) into a Codex thread before advancing the
  monitor cursor, so a failed turn is retried from the bus. `connect` and
  `disconnect` wrap it; both take `<project>/<slug>`.
- **`prune-bus`** wraps the live archive script. **`eval`** takes
  `--state-dir`, `--bus-dir` and `--transcript-glob` so it can run over a
  fixture or a copied estate.
- **`doctor`** reports the invocation, what `annotate` on PATH resolves to,
  every root, the hook script and whether it is registered, and the session
  id, alongside `node`, `lsof` and `codex`.
- **Cloudflare transport** keeps the repo's configuration-free `_auth`
  (`CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`,
  `ANNOTATE_CLOUDFLARE_TUNNEL_ID`, `ANNOTATE_CLOUDFLARE_HOSTNAME`, or
  `ANNOTATE_CLOUDFLARE_ENV_FILE`), accepts the older env-file spellings as
  fallbacks, and preserves an explicit non-loopback origin across re-publishes
  as the live transport did.
- **Skills.** `skills/claude/annotate/SKILL.md` is the live v2.19 text with
  the packaged invocation; its `references/` hold the live references plus the
  one `interaction-contract.md`. The Codex skill and plugin say the same thing
  in Codex wording and point at those references.
- **Tests.** 147 unit tests, up from 94: the decision API, batch idempotency,
  rounds, per-session hook cursors, compact inbox, `ask`, publish-version
  history, shim install, hook registration, eval over a fixture, and the
  monitor lease lifecycle. `tests/conftest.py` sandboxes every root so the
  suite cannot touch a live estate.

## v2.19 Decision rounds, targeted notices, invocation that works (2026-09-17)

Eight failures were measured across the live estate before this release: 903
bus events, 93 `session_push` since 2026-08-04 across 9 slugs of which **100%
were queued**, 8 monitor leases all pointing at dead pids, 315 hook notices,
and 22 of 22 observed `inbox --unread` calls answering "(no new events)". The
labels S1-S8 below are that audit's.

### Runtime (`sync_server.py`)

- **`decision_request` is a real schema, and oversize is an error** (S5). The
  request now carries `context`, `recommendation`, `options` as objects
  `{id, label, consequence, style}`, a `consequences` shortcut, `evidence`
  `[{label, anchor}]`, `impact`, `blocking` and a server-set `requested_at`.
  `prompt` is required. The cap rose from 2048 to 8192 bytes and is enforced as
  **HTTP 413** with a JSON error. The old code stored any dict under 2048 bytes
  and silently dropped anything larger while still answering 200, so agents
  believed cards had been posed that never existed, and every extra field they
  sent was persisted and never rendered.
- **`POST /api/comments` accepts `decision_request`** (S6). Creating a card was
  two round trips — a create whose `decision_request` was dropped by a fixed
  field list, then a mandatory `PUT` — and emitted two events per card.
- **`POST /api/comments/batch`** (S6). `{items, idempotency}`, up to 200 items
  under one store lock. With `idempotency: "anchor"` an existing non-archived
  card by the same author on the same anchor is updated instead of duplicated,
  so a round can be re-posed in place. One bad or oversize item rejects the
  whole batch with nothing written. Emits per-item events plus one
  `comments_seeded`. Before this the only multi-write path was the legacy
  whole-store overwrite, and agents hand-rolled `curl` loops.
- **Review rounds** (S4). `POST /api/comments/<id>/decision {defer_push: true}`
  records the verdict, sets `decision.round_pending`, marks `comment_updated`
  `deferred: true` and emits **no** push. `POST /api/rounds/submit {note}`
  clears every pending flag and emits one `round_submitted` plus exactly one
  `session_push {round: true, comment_ids, verdict_counts, undecided_ids}`.
  `POST /api/rounds/discard` clears the flags and pushes nothing. Previously
  each click emitted its own push, so a session reacted to the first verdict of
  a ten-card round and then waited on the rest.
- **`GET /api/capabilities`** → `{version, batch, rounds, decision_schema,
  decision_request_cap}`. A 404 is how new chrome detects an old server and
  drops to legacy behavior.
- **`latency_s` on every verdict** (S7), from `requested_at` to the decision,
  on both the comment and the `comment_updated` event. Cards posed before this
  release carry no `requested_at` and therefore no latency.
- **`X-Annotate-Session: <id>`** — when present, every event the request emits
  carries `session_id`. Nothing on the bus could previously be attributed to
  the session that caused it.
- New events: `decision_requested`, `comments_seeded`, `round_submitted`,
  `round_discarded` (S7). Every pre-existing endpoint, event and field is
  unchanged in both directions: new chrome against an old server behaves
  exactly as before, and a new server reads old stored data.

### Chrome (`shell.js`, `adapter.js`, `shell.css`, `shell.html`)

- **Cards render what they are asking** (S5). Both the rail card and the inline
  body strip now show context, a "Recommended" badge, each option's
  consequence under its own button, impact and blocking chips, and evidence
  links that scroll to an anchor and flash it. Long context sits behind a
  WAI-ARIA disclosure that opens inline on mobile. Previously only `prompt` and
  `options` were read, so a reviewer saw a bare question with no stakes and no
  recommendation. Cards that recommend are answered 74% of the time against 34%
  for cards that only ask.
- **Round bar** (S4). "Finish review (N)" with "D of M decided", sticky at the
  bottom on mobile and above the rail footer on desktop. Its confirm dialog
  takes a note and offers "Submit review" and "Discard pending". Each pending
  card keeps a "Send now" link that pushes that one card immediately. Round
  mode activates only when capabilities report `rounds`.
- **Owner chip** in the desktop header, read once from `current.meta.json`
  (label, claimed-at, full session id in the tooltip). No liveness polling.
- **"+ Add a note"** under Accept/Reject attaches text to that verdict without
  forcing a `comment` verdict.
- Object options with a custom id post verdict `comment` with text
  `Selected: <label>`, so the verdict enum is unchanged.

### CLI (`cli.py`)

- **`~/.local/bin/annotate` shim** (S1). `publish` writes it before printing
  anything, and `install-shim [--force]` writes it on demand; both refuse to
  clobber a file this skill did not write. Every printed invocation is the shim
  only when `command -v annotate` really resolves to it, and the absolute
  `python3 …/cli.py` form otherwise. On this machine the bare name resolves to
  libgd's image tool in `/opt/homebrew/bin`, and five sessions lost a turn to
  `Usage: annotate imagein.jpg`.
- **Correct session id** (S2). `CLAUDE_CODE_SESSION_ID`, then
  `CODEX_THREAD_ID`, then `CLAUDE_SESSION_ID`. The old code read
  `CLAUDE_SESSION_ID`, which is empty under Claude Code, which is why every
  lease was labelled `interactive-ppid-<n>` and no page could be attributed to
  a session.
- **Ownership at publish** (S3). `publish` stamps `owner_session`,
  `owner_agent`, `owner_label` and `owner_claimed_at` into the registry **and**
  an `owner` object into `current.meta.json`. New `claim <slug>` re-stamps both
  for the current session, for a handoff or a page published before ownership
  existed.
- **Session-keyed inbox cursors** (S3).
  `state/bus-offsets/<session>/<project>/<slug>.offset`, with the old shared
  path kept only for a session with no discoverable id. **Expect one replay:**
  the first notice and the first `inbox --unread` per session after this lands
  re-read that slug's whole history, because no session-keyed cursor exists
  yet. The alternative was seeding every session from another session's cursor.
- **Compact `inbox`** (S3). One line per event with comment id, anchor, author
  and verdict, plus a decisions/undecided summary. Bookkeeping events are
  hidden unless `--all-events`; `--json` keeps the raw shape. It also emits
  `inbox_read`.
- **`ask <slug> --from cards.json`** (S6) poses a whole round in one batch
  call, falling back to per-card `POST`+`PUT` on a server without the route.
  **`cards <slug>`** (alias `open-cards`) lists cards and verdicts straight
  from `comments.json`, with no cursor and no side effects.
- **Monitor hygiene** (S2). `SIGTERM`/`SIGHUP` now raise so the `finally` block
  releases the lease and emits `monitor_exited`; every lease found on this
  machine had been left behind by a SIGTERM, and each one made the UI report a
  listener that was not there. The lease is labelled with the real session id,
  and `monitor_armed` is emitted on arming.
- **The monitor heartbeat is off by default** (S2). It existed only to stop
  Claude Code's Monitor tool reaping a quiet stream, which no longer happens —
  verified 2026-09-17 against a 150-second silent stream — and it cost a wakeup
  every 30 seconds, roughly 120 conversation turns an hour of nothing. Set
  `ANNOTATE_MONITOR_HEARTBEAT_INTERVAL` to a positive number to opt back in
  under a supervisor that needs liveness output. Arm with `timeout_ms: 1800000`
  and re-arm on expiry.
- **The monitor prints only rounds and pushes** (S4). `round_submitted` and
  `round_discarded` joined the advertised event set, but stdout now carries
  only `session_push` and `round_submitted`. Every printed line costs the
  reading agent a turn, and after this release the actionable unit is the round
  rather than the individual click.
- **`publish-version` no longer duplicates history** (S7). History is a set
  keyed on version, updated in place, written under the server's meta lock —
  the unconditional append plus an unlocked read-modify-write had listed every
  version of every observed page twice. Emits `version_published`.
- **The publish gate distinguishes "broken" from "cannot check"** (S8). A
  public stage that meets a Cloudflare Access login page is `UNVERIFIED …
  (Access login)` and exits 0, with the local and tailscale stages' PASS stated
  alongside. Only a genuinely failing hop prints `NOT PUBLISHED`. The old
  behavior called five healthy pages dead and cost 5-10 recovery calls each.
- **`eval`** (S7) runs the new `eval.py` over every bus, every comment store
  and the Claude transcripts, and writes `eval-baseline.{md,json}` into
  `state/logs`. It is exec'd as a subprocess rather than imported so a
  measurement can never run through `inbox` and advance the cursor it is
  measuring. Seven sections: per-slug shape, round shape, verdict-to-reaction
  and unanswered cards, `comment` verdict taxonomy, prompt quality against
  outcome, the transcript trace join, and whether each hook notice reached the
  page's owner or a bystander. It classifies `session_push` and `seen_updated`
  as machinery, which moved 116 in-window events and took the measured agent
  share from 72.1% to 89.6% — a baseline taken before this release is not
  comparable to one taken after.
- New events `page_published`, `page_publish_failed`, `page_claimed`,
  `inbox_read`, `monitor_armed`, `monitor_exited` (S7).

### Hook (`hooks/check-comment-bus.py`)

- **The hook stops eating the inbox's delta** (S3). It keeps its own cursors
  under `state/hook-offsets/<session>/…` and only reads the inbox cursor,
  starting its scan at the later of the two. Sharing one cursor per slug meant
  the first session prompted consumed everybody's delta.
- **Notices go to the page's owner** (S3). A slug owned by another session is
  skipped unless `ANNOTATE_HOOK_ALL=1`; a slug with no owner recorded still
  notifies everyone. 8 of 32 deliveries used to land in a session that did not
  own the page, and in 13 of 25 busy slugs the notices were split across
  unrelated sessions. A page published before this release has no owner
  recorded and therefore still notifies everyone until it is re-published or
  `claim`ed.
- **Reviewer-only counts, with verdicts** (S3). Bookkeeping events and
  agent-authored writes no longer count, which removes roughly 2x of inflation.
  The notice now reads:
  `[annotate] <project>/<slug>: N reviewer event(s) since your last read — verdicts: <id> accept, <id> comment("…"); undecided: N of M cards. Read: python3 <skill>/cli.py inbox <slug> --unread`
  A `round_submitted` prefixes it with `ROUND SUBMITTED:`. When cards are still
  undecided and the newest reviewer event is under three minutes old, it
  appends a warning not to act mid-round.
- Emits `notice_emitted {session_id, slug, count, offset_from, offset_to}`,
  keeps a per-session single-flight lock, and still always exits 0.
  `ANNOTATE_HOOK_DRY_RUN=1` prints what it would say and writes nothing at all,
  and `ANNOTATE_HOOK_ALL=1` ignores owner targeting. Both are for tests, as are
  `ANNOTATE_BUS_ROOT` and `ANNOTATE_STATE_ROOT`.

### Docs

- **SKILL.md rewritten to ≤6 KB.** It now opens with the real invocation, and
  every bare `annotate …` claim that resolved to libgd is gone or qualified.
  The contradiction is gone too: the old file said a session **MUST** arm a
  Monitor immediately after publish and then, forty lines later, said armed
  monitors are for unattended reaction only. There is now one policy — the hook
  when a human is reviewing and turns are coming, `monitor` only when no user
  turn is coming — plus the exact hook string, the rule never to act on a
  partial round, and the rule to verify rendered content in the authenticated
  browser rather than a status code.
- **New `references/decision-cards.md`** (schema, limits, 413, field-by-field
  rendering, round mode, custom option ids, events),
  **`references/building-pages.md`** (placeholders, CANVAS sentinels, the
  `build.py` pattern, the `node --check` lint caveat, Orca browser
  verification, the 6-minute/31-call cost baseline) and
  **`references/telemetry-and-eval.md`** (every event with its fields and emit
  point, `annotate eval`'s seven sections, five regression thresholds:
  unanswered cards past 7 days above 30%, verdict-to-reaction p90 above an
  hour, and any single queued push with an owner recorded, false
  `NOT PUBLISHED`, or notice to a non-owner).
- **`references/cli-reference.md` and `references/architecture.md` rewritten**
  for the shim, session identity, session-keyed cursors, the owner stamp, the
  verification gate, capabilities, batch and rounds.
  `references/durable-tool-architecture.md` was folded into `architecture.md`
  and deleted.
- Known and unfixed (S8): the live skill dir and the `agent-annotate` repo have
  diverged in both directions and neither is a deployment of the other. The
  merge plan is not part of this release.

## v2.18.1 Heartbeat env override + attended-review guidance (2026-07-25)

Follow-up to the v2.18 monitor heartbeat, based on live-test feedback: the
heartbeat lands as a main-thread turn per line under Claude Code's Monitor
tool (~120 turns/hour of noise). Since the reaper kills at ~60s of silence,
the interval can't simply be raised.

- **`ANNOTATE_MONITOR_HEARTBEAT_INTERVAL` env var** (`cli.py`). Overrides the
  default 30.0s. Set to a value `<= 0` to disable heartbeat entirely — only
  safe when the monitor is launched OUTSIDE the persistent Monitor tool (plain
  shell, `Bash --run_in_background`, process supervisor). Invalid values print
  a stderr warning and fall back to 30.0.
- **SKILL.md § 6** now documents that armed monitors are for unattended
  reaction and the silent `check-comment-bus.sh` hook is the strictly-better
  default for pages under active human review.
- Deferred: routing the heartbeat to stderr instead of stdout as a possible
  low-noise liveness signal — hypothesis, untested against Claude Code's
  Monitor reaper. Do not ship without a real before/after under the tool.

## v2.18 Concurrency hardening (2026-07-25)

Root-caused by the 2026-07-25 skill-audit incident: a peer session republished
a different slug from another worktree while launchd was mid-restart on an
unrelated port, and Chang saw BAD GATEWAY on the tunnel URL. `cli.py` had no
coordination across worktrees/sessions for the two files every `publish`/
`unpublish` mutates.

- **Port-liveness check** (`_port_listen_pid`, `cli.py`). Before trusting a
  candidate port as free, `_find_free_port_after` now also asks `lsof` who is
  actually LISTENing there. If a foreign PID holds it, that PID is alive, and
  this slug's own last-known PID is dead, the candidate is skipped — a stale
  state-file registration can no longer cause `publish` to claim a port a
  launchd-restarted or peer-session process already owns. Falls back to the
  existing OS bind-test only (with a stderr warning) if `lsof` is unavailable;
  never hard-fails the publish over this check. Exhausting the port range
  raises an error naming the conflicting PID(s).
- **Advisory locks on shared read-modify-write files** (`_flock`, `cli.py`).
  `state/<project>.json` (publish/unpublish) and the remote Cloudflare tunnel
  config (GET-mutate-PUT, via the `cloudflare` transport) are now serialized
  end-to-end with `fcntl.LOCK_EX` lock files under `state/locks/`. Without
  this, two concurrent sessions publishing into the same project could each
  load the state dict, mutate their own slug, and write the whole dict back —
  silently dropping the other's entry. Non-blocking first, then a 30s
  poll-and-retry, then a clear error naming the stuck lock rather than
  blocking forever on a crashed peer.
- **Monitor heartbeat** (`cmd_monitor`, `cli.py`). Emits
  `ANNOTATE_MONITOR_HEARTBEAT` every 30s of bus quiet so Claude Code's
  persistent Monitor tool doesn't reap the stream and SIGTERM the process
  (observed: exit 143 at ~60s on a quiet bus). See SKILL.md § 6.

## v2.17 Chrome is served, never baked (2026-07-25)

User-reported: "can we have it so that these types of updates occur across the
board without having to rewrite/update them? as agent-annotate is about keeping
the UI aspects deterministic ... while the skills aspect instructs that agent on
how to use it."

v2.16 had to hand-patch each baked page to fix the `<select>` hijack, because
legacy slugs froze a copy of the chrome into every published version. Shell
slugs got the same fix for free. That asymmetry is now gone.

- **Request-time content extraction** (`extract.py`). `template.html` brackets
  its canvas with `<!-- CANVAS CONTENT -->` sentinels, which survive baking
  verbatim — verified across all 11 published version files spanning three
  template generations. The server recovers the author's content by string
  slice (no HTML parsing), re-encodes `ANCHOR_REGISTRY` into the
  `anchor-registry-data` JSON `adapter.js` reads (tolerating the older JS
  object-literal form: single quotes, bare keys, trailing commas), and serves
  it through the universal shell.
  - Happens on every request and writes **nothing** to disk. That is what makes
    it universal: a page picks up the current chrome on its next request, with
    no migration to run and no duplicate to go stale.
  - An explicit `content/<version>.html` still wins, so hand-tuned extractions
    (the `schema` slug) are untouched.
  - A document without sentinels keeps the old direct-serve behavior.
  - Measured: 2.3 ms for a 100 KB page, 23 ms for the 344 KB / 958-entry one.

- **Anchor preservation verified, not assumed.** Every `anchor_id` in every
  `comments.json`, matched against the version its comments were filed on,
  resolves in the extracted document. The two apparent misses were confirmed
  pre-existing: one orphan absent from the original baked file, and 900
  `lead-universe-probe-review` rows built at runtime from `data/*.json` that
  were never in the static HTML either. `comments.json` is never touched.

- **`cmd_migrate` no longer copies the baked page into `content/`.** That was
  worse than leaving it absent: the artifact's chrome script has no iframe
  guard, so it kept running beside `adapter.js` — two click handlers, two
  comment paths — and the older baked handler went on swallowing clicks on
  native controls. The byte-copy would not have fixed the `<select>` bug.

- **`openPopover()` shim in `adapter.js`.** In-canvas affordances ("comment on
  this row") call the global the old chrome defined; they are guarded by
  `typeof`, so without the shim they fail silently. Routed through the normal
  pin-click path.

- **Versions rail collapse** in the legacy template, mirroring the feedback
  rail with the Lucide `panel-left-*` family (a left panel reverses the
  direction: collapse points left, expand right). One `wireRail()` serves both;
  they collapse independently and persist separately.

- Interaction contract gains item 15: chrome is served, never baked.
  SKILL.md §7 now states the chrome is the server's job — do not hand-patch a
  published page's chrome, because the server does not serve it.

All 9 running page servers restarted onto the new runtime and verified: every
one now serves the universal shell, including the 5 that were baked.

## v2.16 Interactive controls act natively; conventional rail toggle (2026-07-24)

User-reported: "for the lead-universe-probe-review page, i cannot select from
the dropdown fields because a comment box appears instead." Click-to-comment is
registered in the CAPTURE phase and calls `stopPropagation()`, so anything its
bail-out list fails to name never receives its own click at all — a native
`<select>` never opened its dropdown.

The two front-ends had drifted. `adapter.js` (universal shell) excluded
`a[href], button, input, textarea, select, .col-resize-handle, th.sortable`;
`template.html` (legacy single-file artifact) excluded
`.col-resize-handle, .title-collapse-toggle, .alink, a[href], button, th.sortable`
— **no `input`, no `select`, no `textarea`**. Every legacy artifact therefore
swallowed clicks on every text field, checkbox and dropdown, while the shell
swallowed `<summary>`, `<label>`, `<option>` and all ARIA widgets.

- **Shared `INTERACTIVE_SEL`** — one list, byte-identical in `template.html`
  and `adapter.js`: native form controls, links, `option`/`optgroup`, `label`,
  `summary`, media with `controls`, the ARIA widget roles (`button`, `link`,
  `checkbox`, `radio`, `combobox`, `listbox`, `option`, `menu`, `menuitem`,
  `menuitemcheckbox`, `menuitemradio`, `slider`, `spinbutton`, `switch`, `tab`,
  `textbox`, `searchbox`), `[contenteditable]`, `[tabindex]:not([tabindex="-1"])`,
  and the artifact chrome classes. Everything else stays annotatable, so
  click-anywhere-to-comment is unchanged.
  - `[data-annotate-interactive]` — author opt-in to exclude a custom widget.
  - **Alt/Option-click** — forces a comment on an excluded element, so
    controls do not become permanently un-commentable.

- **Feedback rail collapse/expand** — the legacy `template.html` gained the
  collapse affordance the universal shell already had. Single toggle following
  the WAI-ARIA APG disclosure pattern: `aria-expanded` on the *button* (never
  the panel), `aria-controls="panel-body"`, and an accessible name that flips
  with state (`Collapse`/`Expand feedback panel`) because it doubles as the
  tooltip on an icon-only control. State persists in
  `localStorage['annotate:panelCollapsed']`. Collapsed leaves a 44px rail that
  still carries the toggle and the comment count; `display:none` on the rest
  also takes it out of the tab order. Collapsing resizes the canvas, so
  `renderBadges()` re-runs on every toggle.
  - The comment badge now renders the number and the word as separate spans
    (`.cnt-n` / `.cnt-w`) so the collapsed rail shows just the count without
    the label overflowing; an `aria-label` keeps the full phrase in both states.

- **Conventional rail iconography** — replaced the `»`/`«` guillemets in
  `shell.html` (versions rail *and* feedback drawer) and the legacy template
  with **Lucide `panel-left-*` / `panel-right-*`** (ISC License, © Lucide Icons
  and Contributors) inline SVG. The panel-pictogram-plus-chevron form is
  unanimous across Material Symbols, Primer Octicons, Lucide, Fluent and
  Carbon; the collapse chevron points *toward* the rail's own edge and the
  expand chevron away from it, and the glyph flips with state. Guillemets were
  rejected deliberately: they are quotation marks, carry no panel semantics,
  and the Dingbats chevrons (U+276E/U+276F) are subject to emoji-font
  substitution that CSS `color` cannot override. Targets are ≥24px per
  WCAG 2.2 SC 2.5.8.

- **Tests** — `tests/browser/test_interactive_controls.py` (shell path) and
  `tests/browser/test_legacy_template.py` (legacy path, which had *no*
  coverage of any kind — this is how the drift went unnoticed). Both verified
  to fail against the pre-fix code before being kept. The legacy suite renders
  `template.html`'s placeholders directly, since nothing in the repo renders it.

## v2.15 Mobile-optimized reviewer shell (2026-07-19)

User-reported: "the page doesn't seem to be mobile optimized at all" — shell.css
had zero `@media` queries, so a phone got the desktop three-column layout
(180px rail + flexible content + fixed 380px drawer) crushed into ~390px.
Every rule below lives inside `@media (max-width: 768px), (max-height: 480px)`
(the height branch catches a landscape phone, e.g. 844×390, which is wide
enough to read as "desktop" by width alone) — desktop above the query is
byte-for-byte unchanged, verified by comparing computed layout dimensions at
1440×900 and 1024×768 before and after (header 52px, rail 180px, drawer
380px, drawer `position:static` — identical).

- **Bottom-sheet drawer** — the comment drawer becomes a `position:fixed`
  sheet (85vh, rounded top corners, drag-handle bar), toggled by
  `body.is-mobile-sheet-open` (`shell.js` `setMobileSheetOpen`/
  `isMobileSheetOpen`) rather than the desktop `.collapsed` rail mechanism —
  the two never apply to the same element at once (`wireRailCollapse`
  branches on `isMobileLayout()`, and a stale `annotate:drawerCollapsed`
  localStorage flag from a prior desktop session is no longer replayed on a
  phone). A floating action button (bottom-right, safe-area-aware) shows the
  total comment count and an unread badge and opens the sheet; it hides
  itself while the sheet is open. Sheet open/scroll state lives in module
  state / a body class, so the 8s poll's routine re-render never yanks the
  sheet shut or the list back to the top — `renderDrawer()` now saves and
  restores `#drawer-body.scrollTop` around its innerHTML swap (skipped only
  when a reply textarea just reclaimed focus, so that existing behavior
  isn't fought).
  - `focusSidebarCard()` (pin → card reverse lookup) and
    `goToCommentLocation()` (card → content "go to location") each drive the
    sheet in the direction that makes the result visible: focusing a card
    opens the sheet if it was closed; navigating to content closes it if it
    was open, since content sits entirely behind the sheet on a phone.
- **Version rail → header `<select>`** — the desktop rail (`.vrail`) is
  hidden outright; a native `<select>` takes the `#hdr-sub` "Version vN"
  slot in the header, rebuilt by `renderMobileVersionSelect()` every time
  `renderVersionRail()` runs so the two can never drift apart. Each option
  carries the same "needs my review" count the rail's red badge shows, as a
  `(N)` suffix, so that signal isn't lost in the mobile layout.
- **Create-comment and pin popovers → bottom sheets** — `positionPopover()`
  and `positionPinPopover()` skip their dynamic click-anchored left/top math
  under `isMobileLayout()` and let shell.css's `left:0;right:0;bottom:0`
  rule fully own placement instead — an x/y-anchored popover is exactly the
  "renders off-screen on a 390px phone" failure mode this avoids. A shared
  `#mobile-dialog-backdrop` dims the content behind whichever one is open
  (tap it to dismiss). Comment/decision textareas are 16px on mobile (was
  11–13px) so iOS doesn't zoom the page in on focus.
- **Touch tap targets ≥44px** — chips, toggle buttons, rail-card action
  links (Accept/Reopen/Archive/Re-pin/Change verdict), go-to-location and
  reply-submit buttons, the body-inline decision strip's Accept/Reject/
  Comment/Change buttons, and the FAB are all ≥44px on mobile. Pins stay
  visually compact (`PIN_SIZE_MOBILE = 26`, up from the desktop 18px — "scale
  up on touch devices" without blanketing a dense diagram at a literal 44px
  dot) but gain an invisible 44px tap box via a `::before` pseudo-element
  inset -9px on each side — pseudo-elements share their host's hit box, so
  this widens the tappable area without moving the rendered dot.
  `clampPinLeft`/`pinPoint`/`PIN_SPACING` all read pin size through a new
  `PIN_SIZE()` function (was a `const`) so the clamp math is correct at
  either size; re-verified at 390px width (pins land 8px from the edge, the
  same inset the desktop clamp always used).
- **Touch equivalent of hover-linking** — hovering a pin/anchor/strip has no
  touch analogue, so tapping a pin now lights up its anchor row
  (`annotate-anchor-hl`, the same class `wireHoverLinking` uses) for 1.5s
  synchronously with opening the popover/card, confirming the pin↔row
  pairing the way a mouse user's hover already does. Strips sit in-row
  already and need no equivalent.
- iOS specifics: `viewport-fit=cover` added to the viewport meta tag, FAB
  and sheet bottom padding read `env(safe-area-inset-bottom)`, interactive
  elements get `touch-action: manipulation` (no 300ms delay / accidental
  text selection on a fast tap).
- The header's Push-to-session button collapses to icon + counter on
  mobile (`.push-session-label{display:none}`); the transient "✅ Sent…" /
  "⏳ Queued…" status text it shows for 3s after a push still renders in
  full (a plain-text `textContent` write, unchanged), and the reset callback
  was changed from `textContent` to `innerHTML` so it restores the
  icon/label span structure afterward instead of flattening it permanently
  on the first push of the session.

QA: Playwright viewport-resize passes at 390×844 (portrait), 844×390
(landscape — confirms the height-based branch of the media query), 768×1024
(tablet boundary), plus 1440×900/1024×768 desktop regression, against an
isolated scratch copy of a real slug's data (never the live 8799–8810
servers). Verified end-to-end: decision accept/reject with server-side
persistence (`decision_history` append), comment creation with server-side
persistence, cross-anchor pin popover rendering as a bottom sheet, version
switching, and zero horizontal overflow at 390px in both the shell and the
content iframe.

## v2.14 Verdict reversal + pin/row visual tying (2026-07-19)

Two UX fixes driven by a real incident: the user clicked Reject on decision
D8 by mistake with no way to reverse it, and separately mis-attributed pin
"#13" to the wrong table row ("pin on adjacent row looked like it was for
decision 7").

- **Change verdict** — a resolved decision block (rail card AND body strip)
  now shows a "↺ Change verdict" / "↺ Change" link next to its chip whenever
  `c.decision_request` is still present (i.e. hasn't been explicitly
  withdrawn). Clicking it re-renders the Accept/Reject/Comment buttons for
  that one card/strip, with a "Changing verdict — currently X" note and a
  Cancel link that restores the chip without submitting anything. Open state
  is tracked in a module-level map (`decisionChanging` in `shell.js`,
  `stripChanging` in `adapter.js`) keyed by comment id, so the 8s poll's
  routine re-render never silently snaps a mid-correction card back to its
  chip. Submitting a new verdict (or Cancel) clears the flag.
  - `sync_server.py`'s `_v2_post_decision` already overwrote `c["decision"]`
    unconditionally on every call — re-posting a verdict against a server
    running this build worked with no server change required. It now ALSO
    detects that overwrite: when `c["decision"]` already exists, the prior
    decision is appended to `c["decision_history"]` (oldest first) before
    being replaced, and both bus events it emits (`comment_updated` and
    `session_push`) carry `revised: true, prior_verdict: <old verdict>` so a
    monitoring agent sees an explicit correction rather than an ordinary
    first vote. A comment's first-ever decision is completely unaffected by
    this branch — byte-identical to v2.13 behavior.
  - The reply text makes the reversal explicit too: an accept/reject revision
    reads "↺ Changed to ✓ Accepted (was ✗ Rejected)"; a comment-verdict
    revision appends a "(revised verdict; was <prior label>)" line after the
    new comment text.
  - `shell.js`'s pins payload (`sendCommentCountsToFrame`) now sends
    `decisionRequest` whenever `c.decision_request` exists — resolved or not
    — instead of only for an unresolved one; `decisionVerdict` and the
    boolean `decision` (pin-emphasis) flag keep their existing meaning
    unchanged. `adapter.js` reads "`decisionRequest` + `decisionVerdict` both
    present" as resolved-but-changeable and renders the strip's "Change"
    button accordingly. An adapter predating this fix simply ignores the
    extra field and shows a plain chip against a new shell — graceful
    degradation, not an error; equally, a new adapter served by an old shell
    (which never sends `decisionRequest` once resolved) just never shows the
    button.
- **Pin/row visual tying** — kills the adjacent-row ambiguity from two
  angles:
  - Vertical centering: `adapter.js`'s `pinPoint()` legacy (non-granular)
    corner placement put the pin at the anchor's top-right corner, which for
    a table row sits exactly on the shared boundary with the row above —
    readable as belonging to either one. Fixed a follow-up bug from the
    first pass at this: real decision-table rows run 73-165px tall, well
    past the original `rect.height <= 60px` guess, so that predicate never
    actually fired for the rows the incident happened on. Centering now
    keys off the placement element's own tag (any real `<tr>`, whatever its
    height) OR the `<=60px` height check, so it also covers a short
    non-table-row anchor. Centered anchors get their pin vertically centered
    inside their own row band instead (`renderBadges` renders this case
    without the corner path's `translate(0,-100%)` bottom-anchor shift, so
    the returned `top` IS the
    pin's rendered center). Non-`<tr>` elements over 60px, granular
    (click-offset) pins, and the existing collision-nudge logic are all
    unchanged.
  - Hover linking, both directions, for every pin/anchor/strip pairing:
    hovering a pin outlines its anchor element (`annotate-anchor-hl`:
    2px indigo outline + faint tint); hovering an anchor — or a body-inline
    decision strip sitting at/beside it — scales up and rings its pin(s)
    (`bpin-hl`). One pair of delegated `mouseover`/`mouseout` listeners
    (`wireHoverLinking`, `adapter.js`), no per-element wiring needed as new
    pins/strips render.
  - Strip anchor label: a body-inline decision strip's header now shows the
    anchored row's own registry name (e.g. "D7: Scoring weights") as a small
    muted line above the prompt, sourced from `adapter.js`'s existing
    `ANCHOR_REGISTRY`/`anchorName()` — no new payload field needed since
    artifact anchor names already carry this identifying text.

## v2.13 Body-inline decision strips (2026-07-18)

- **Body-inline decision strips** — v2.12 rendered a decision_request's
  Accept/Reject/Comment controls only on the rail card. User-reported: "i
  don't see the ability to quickly accept/reject/comment on any of the
  decision points in the body area (not the right comment rail)." `adapter.js`
  now injects the same affordance directly at the anchored element inside the
  content iframe, in addition to (not instead of) the rail card:
  - `tr` anchors (the real case: decision-table rows) get a sibling `<tr>`
    with a single `colspan` `<td>` holding the strip — real document flow,
    nothing overlaps.
  - Other block/flow anchors get an `insertAdjacentElement('afterend', …)`
    block.
  - Anchors where DOM-flow injection can't apply or throws (inside `<svg>`,
    a `try/catch` failure) fall back to an absolute-positioned overlay strip
    in a new `#annotate-strip-layer`, clamped into the viewport the same way
    `clampPinLeft` clamps pins.
  - Strip content is built with `textContent` only, never `innerHTML`, since
    `decision_request.prompt` is store/agent-controlled data.
  - Clicking Accept/Reject posts immediately; Comment reveals an inline
    textarea (Ctrl/Cmd+Enter submits, matching every other composer in the
    tool). Buttons disable in flight; on response the strip swaps in place to
    a compact verdict chip (`✓ Accepted` / `✗ Rejected` / `✓ Commented`
    styling), and a new `annotate:decision-posted {commentId}` postMessage
    tells the shell to `refreshStore()` immediately — the rail card and the
    strip both reflect the resolution without waiting on the 8s poll.
  - Both surfaces call the identical `POST /api/comments/<id>/decision`
    endpoint and the identical old-server (pre-`/decision`, 404/405)
    composite fallback (`reply` + status `PUT` + `push`).
  - `shell.js`'s pins payload (`sendCommentCountsToFrame`) now carries
    `decisionRequest: {prompt, options}` for an unresolved decision and
    `decisionVerdict` for a resolved one, alongside the existing boolean
    `decision` flag used for pin emphasis.
  - Strips rebuild only on an actual `annotate:comment-counts` message (data
    changed), never on the resize/scroll-driven badge-refresh cadence that
    also repositions pins — this keeps the strip-injection DOM mutations from
    ever feeding back into the badge `MutationObserver` and looping. Ordering
    within that handler matters: strips are (re)built BEFORE `renderBadges()`
    runs, so pins measure their anchors' post-shift positions, not
    pre-shift ones.
  - Clicks landing on non-button parts of a strip (prompt text, padding) are
    explicitly excluded from click-to-CREATE and from the granular-target
    text-quote scan (`[data-annotate-strip]`), so a strip can never be
    misread as a click on its underlying anchor or as a match for another
    comment's captured quote.

## v2.12 One-click decision buttons (2026-07-18)

- **T19 · One-click decision buttons** — an agent poses an accept/reject/
  comment question on a specific card via `PUT .../comments/<id>
  {"decision_request": {"prompt": ..., "options": [...]}}`. The card renders
  a pulsing, high-emphasis decision block with large Accept/Reject/Comment
  buttons above its normal actions. A click on Accept/Reject submits
  immediately; Comment reveals an inline textarea. Every path goes straight
  to `POST /api/comments/<id>/decision`, which sets `c.decision`, appends a
  matching thread reply, transitions status (`accept` → `user_confirmed`,
  `reject`/`comment` → `open`), and performs the same monitor-lease push as
  the existing per-comment push button — there is no separate "Push to
  session" step. `sync_server.py` gained a shared `_compute_delivery()`
  helper so the bulk-push, single-push, and decision routes stop duplicating
  the monitor-lease lookup. Old servers predating `/decision` (404/405) fall
  back client-side to reply + status PUT + push; `c.decision` is never set
  server-side in that path, so the buttons stay live after a refresh —
  accepted degraded behavior on an un-upgraded server, not a bug.
- **Emphasized decision pins** — content-doc pins for a comment with an
  unresolved `decision_request` render in a distinct pulsing indigo
  (`adapter.js` `.bpin-decision`), separate from the existing unread/cluster
  pin styling.
- **Ctrl/Cmd+Enter everywhere** — reply boxes and the new decision-comment
  box now submit on Ctrl/Cmd+Enter, matching the create-comment popover's
  existing behavior.
- **Pin overflow fix** — a pin placed at the corner of a wide/overflowing
  element (e.g. a table row wider than its own scroll container) could
  render past the visible viewport edge and inflate the document's
  horizontal `scrollWidth`, forcing an unwanted scrollbar at ~1024px
  viewport widths. `adapter.js`'s `renderBadges()` now clamps a pin's final
  horizontal position into the visible viewport (8px inset) before
  rendering; vertical position is untouched since normal page scroll is
  expected. Verified with a scratch document containing `table.tbl{min-width
  :460px}` at 1024px width: `document.documentElement.scrollWidth` no longer
  exceeds `clientWidth`.

## v2.11 Granular pins + exclusive monitor ownership (2026-07-14)

- **T16 · One-click pin reverse lookup** — clicking an individually numbered
  pin now expands the feedback rail and focuses that exact numbered comment
  card. Only aggregate pins open the intermediate chooser.
- **T17 · Click-position pin placement** — the shell now sends each comment's
  stored inner target and click offset to the universal adapter. New comments
  render their number at the applicable point inside the larger anchor box;
  legacy comments without target data stay at the anchor corner. The same
  overlay geometry works for HTML and SVG and refreshes with nested scrolling.
- **T18 · Exclusive per-page monitor ownership** — one live owner lease is
  allowed per project/slug. `--owner` records the managing interactive session;
  `--takeover` performs an explicit handoff by stopping the old monitor process
  while leaving the persistent web server, bus, and queued-delivery cursor
  intact. The monitor status API exposes sanitized owner metadata.

## v2.10 Deterministic scrolling + diagram jumps + truthful session delivery (2026-07-14)

- **T12 · Deterministic content scrolling** — replaced the timing-sensitive
  `body{height:100vh;overflow:hidden}` heuristic with an explicit extracted-doc
  contract in `adapter.js`. The iframe viewport always owns vertical scrolling,
  legacy `.canvas-area` boxes grow with the active tab, and responsive rules can
  no longer stack every `.tab-panel` merely because shell rails narrow the
  iframe. Diagram widgets retain their own two-axis overflow and fullscreen.
- **T13 · Universal diagram-cluster jumps** — `adapter.js` now owns
  `.er-cluster-jump` controls for both baked SVGs and Plot-backed diagrams. It
  finds semantic node kinds and centers them in `#er-container`, replacing the
  stripped v4.6 handler and avoiding diagram-specific pixel coordinates.
- **T14 · Live session monitor transport** — new `annotate monitor <slug>`
  command creates a live PID/bus lease and tails every actionable event,
  including `session_push`. Push endpoints now return `active_monitor` vs
  `queued`, a monitor count, and a delivery id. The button says "Sent to active
  session" only with a verified lease; otherwise it says "Queued — no monitor
  armed." A separate delivery cursor replays events queued while no monitor was
  active. The UserPromptSubmit hook remains the fallback, not the real-time
  transport.
- **T15 · Exact push scope** — bulk push now sends only open comments with
  user activity newer than their previous push. The server and toolbar badge
  share the same rule, so managing sessions do not receive older open feedback
  again and the reported delivery count matches the button counter.

## v2 (initial v2 release)

The v2 redesign adds:

- Per-anchor comment threads (open → addressed_by_agent → user_confirmed → archived)
- In-artifact version pivot (`?v=vN` hard reload, Figma-style)
- Multi-author identity via Cloudflare Access SSO header
- Transport-agnostic publishing (Cloudflare Tunnel today; Tailscale stub for tomorrow)
- NDJSON event bus so a hook can wake Claude when new comments land
- Directory-based slugs (not single-file artifacts)

## v2.1 UI features (2026-06-28)

- **F1 · Push-to-session button** — sticky header button "Push to session
  (N)" with live counter. Click flags every open comment. Per-comment
  "Send" link does the same for one comment. Backed by `POST
  /api/push-session` (all open) and `POST /api/comments/<id>/push`
  (single).
- **F2 · Mermaid diagrams** — `mermaid@10.9.1` loaded via CDN with SRI.
  Any `<pre class="mermaid">` block renders as interactive SVG; each node
  and edge gets a `data-anchor-id="mmd:<diagram-id>:node:<key>"` (or
  `:edge:<n>`) so users can click individual diagram parts to comment.
  Rendering is lazy: only blocks whose tab is currently active render, so
  blocks inside hidden tabs render on first tab-switch.
- **F3 · Collapsible title block** — `.doc-title-block` collapses to a
  thin breadcrumb bar on every tab except `panel-overview`. Manual toggle
  button included.
- **F4 · Tab-level fallback anchor** — every `.tab-panel` gets
  `data-anchor-id="tab:<name>"` at init so users can comment on an entire
  tab when no specific section is the right target.
- **F5 · Code-as-table** — emit a `<table class="dict-table">` instead of
  a `<pre>` block when the source is a dict-shaped Python/SQL constant;
  gives the user real columns + per-row anchors.
- **F6 · Sort + resize on every `table.tbl`** — vanilla JS
  `enhanceAllTables()` adds: click-to-sort with up/down indicators,
  drag-to-resize handles on every column edge (except the last), column
  separator lines, row hover highlight.

## v2.2 Review-UX rework (2026-07-13)

Research-grounded (R1/R2/R3 reports, 2026-07-12) rework of the universal
shell's commenting loop:

- **Card-click navigation (T1)** — clicking anywhere on a sidebar card
  (not just the "→ Go to location" button, which stays) switches version
  if needed, scrolls to the anchor, and pulse-highlights it. `general:*`
  cards no-op gracefully (they have no location by design).
- **Shared numbering (T1b)** — every comment gets a stable per-version
  number (creation order, archived included so accepting never renumbers
  neighbors). The number renders on the sidebar card (`#7`) and on the
  page pin (`7`) — the shared key that disambiguates two comments on the
  same section (Markup.io pattern).
- **Pin → comment reverse lookup (T2)** — pins are now clickable:
  clicking one opens a popover listing that pin's comment(s) (text,
  status, agent response) and focuses the matching sidebar card. Anchors
  with ≤3 comments get individual numbered pins side by side; 4+ collapse
  into a cluster pin whose click lists all. Clicking the anchor's own
  text still opens the CREATE popover (pin clicks take precedence via
  capture-phase routing in adapter.js).
- **Per-comment read model (T3)** — new `read-state.json` sidecar +
  `GET/POST /api/read-state` (per-author, like seen.json). A comment is
  read on engagement (card click, goto, pin popover, acting on it) —
  never on page load. Agent activity (response/status/reply) shifts the
  comment's activity sig, re-marking it unread with a "↑ NEW reply" chip
  (vs "Unread" for never-engaged). Drawer header shows an unread count
  badge; "Unread first" ordering toggle; "Mark all read" button.
- **Version visibility (T4)** — drawer defaults to the viewed version's
  comments; persistent "All versions" toggle (localStorage) shows every
  version's; every card carries a version chip. No version tags are ever
  rewritten (Frame.io/W3C immutable-birth-version model).
- **Live-sync polish** — the 8s poll now skips re-render when nothing
  changed, and renderDrawer preserves in-progress reply drafts and focus
  across re-renders (previously a half-typed reply was silently wiped).
- Popover coordinates from the iframe are now translated by the frame's
  offset (create popover used to open ~180px left of the click).

## v2.3 Granular anchors (2026-07-13, same-day follow-up on user feedback)

- **Granular target capture** — every new comment records the innermost
  element the user actually clicked, W3C-multi-selector style (R2 report):
  inner data-anchor id / DOM id, CSS path relative to the registered
  anchor, normalized text quote (160 chars), fractional click offset.
  Stored on the comment (`target`) AND emitted in the bus
  `comment_created` event. Server caps the payload at 4KB.
- **Granular goto resolution** — verify-then-degrade order: inner anchor
  id → DOM id → relative CSS path (quote-verified) → tightest
  quote-containing element → section anchor → explicit "location
  unavailable". Pulse lands on the exact inner element; never a
  wrong-but-plausible one.
- **Box-pin subtree aggregation** — clicking a pin on an outer box lists
  ALL comments anchored within that box's DOM subtree (its own + nested
  registered anchors), grouped by anchor; each entry click jumps to its
  exact location and focuses the sidebar card.
- **Re-pin** — per-card "Re-pin" action arms a one-shot mode (banner in
  the frame area): the next click in the content doc becomes the
  comment's new location, saved via PUT as `target` +
  `reanchor:{strategy:"manual-repin"}` provenance; PUT also supports
  anchor_id moves (record relocates between store keys). Creation
  records are never rewritten.
- **Retroactive re-anchor** — comment records/bus events carry NO
  sub-section payload historically, so retro-fitting is generally
  impossible (forward-only). Exception applied: the 5
  ontology-2026-07-12 comments were mapped ordinally to the 5 decision
  cards (user-confirmed mapping; confidence 0.9/0.9/0.9/0.6 + 1
  section-overall), as additive `target`+`reanchor` fields plus
  `comment_reanchored` bus events.

## v2.4 Review-loop fixes (2026-07-13, user-reported T6/T7/T8)

- **T6 · Push badge clears after push** — the counter now counts open
  comments with user-side activity NEWER than their last push
  (flagged_at), instead of all open comments; a successful push zeroes
  and disables the button, a new user reply re-arms it. (Was: "1
  remaining" forever after pushing, because pushing flags but never
  closes.)
- **T7 · Collapsible rails** — both the version rail and the comment
  drawer collapse to 30px strips (« / » buttons; strip click restores;
  state persists in localStorage; drawer auto-expands on pin/card
  focus; collapsed drawer strip shows the unread count). Fixes the
  expanded-ER-diagram squeeze: the diagram's fullscreen is
  position:fixed INSIDE the iframe, so its 100vw ends where the drawer
  begins — collapsing both rails reclaims ~530px (measured 1040→1540px
  at 1600px viewport).
- **T8 · Reply box clears on post** — successful replies clear the
  textarea before the re-render (the v2.2 draft-preservation would
  otherwise re-inject the posted text forever); failed posts keep the
  text; unposted drafts in other cards still survive re-renders.

## v2.5 Edge-cache bypass (2026-07-13, urgent — stale shell behind Cloudflare)

Users behind the Cloudflare tunnel kept receiving the OLD shell after
deploys: the pre-v2.5 server sent no cache headers, Cloudflare edge-cached
.js/.css by extension, and the shell referenced its assets with bare
unversioned URLs — so hard refresh re-fetched the same stale edge keys.
Two-layer fix in sync_server.py (universal; v1/legacy slugs unaffected):

- **mtime-stamped asset URLs** — `_v2_serve_root` rewrites the served
  shell.html's `shell.css`/`shell.js` refs to `?v=<int st_mtime>`;
  `_v2_serve_content` stamps the injected `adapter.js` ref and the
  rewritten slug-local `diagram-plot.js` ref. A changed file mints a NEW
  edge cache key instantly — no purge needed.
- **`Cache-Control: no-store, max-age=0, must-revalidate`** on every
  .js/.css response (skill assets + static fallthrough) and on the served
  shell.html, so the edge never caches shell chrome again. Other
  responses keep `no-cache`.

## v2.6 Reply auto-reopen + scroll-lock release (2026-07-13, user-reported T9/T10)

- **T9 · User reply auto-reopens** — a reply by a non-agent author on an
  `addressed_by_agent` comment flips it back to `open` server-side
  (records reopened_at/reopened_by; bus `comment_reply` event carries
  `auto_reopened` + old/new status). Agent (`agent:*`) replies never
  auto-reopen. The user no longer needs a separate Reopen click after
  replying.
- **T10 · Viewport scroll-lock release (adapter)** — extracted content
  docs carried their pre-extraction app-shell CSS
  (`body{height:100vh;overflow:hidden}`) whose inner scroller the chrome
  removal left height-unconstrained: JS scrolling (goto) worked but
  wheel/trackpad/keyboard scrolling was dead on EVERY tab — body
  overflow:hidden propagates to the viewport and blocks user-input
  scroll. `fixViewportScrollLock()` in adapter.js releases the lock at
  init, only when demonstrably broken (document taller than viewport AND
  no functional inner scroller) — intentional app-shell layouts are left
  alone. Verified: wheel scrolls v4-6 (all 12 tabs), v4-2, and
  ontology-2026-07-12; diagram fullscreen enter/exit unaffected.

## v2.7 P0 scroll regression + auto-collapse + draft persistence (2026-07-13)

- **P0 · Scroll-lock back-off fixed** — v2.6's release heuristic backed off
  whenever ANY ≥50%-viewport-height overflow-auto element existed; at
  narrow windows (rails open at a ≤1290px window → iframe ≤720px) the
  scrollable ER diagram WIDGET (#er-container) satisfied it and the whole
  page stayed locked (wheelY=0 at 1280×800, reproduced). Back-off now
  requires a genuine FULL-PAGE inner scroller (≥90% viewport height AND
  ≥70% width), and the check re-runs on resize (content media queries
  restructure below 720px — tab panels stack). Verified: wheel scrolls
  v4-6/v4-2/ontology at 1600×1000, 1440×900 AND 1280×800.
- **P1 · Fullscreen auto-collapse** — adapter detects any large fixed
  overlay (diagram ⛶) via the existing mutation cadence and notifies the
  shell ('annotate:content-fullscreen'); the shell auto-collapses both
  rails for the duration and restores prior states on exit (never
  persisted). The user never sees rail occlusion without acting.
- **T11 · Draft persistence** — reply drafts (per comment id) and
  general-feedback drafts (per version) live in a localStorage-backed
  store: they survive re-renders, VERSION SWITCHES, and reloads; cleared
  on successful post. Live input capture, 400ms debounced save.
- **Process** — REGRESSION-CHECKLIST.md (R1-R18) added to the report dir;
  regression_full.js runs the complete list (throwaway server for write
  paths, live read-only) and appends results to the checklist run log.
  22/22 green on this change.

## v2.8 PATH-based asset versioning (2026-07-13, third stale-delivery fix)

?v= query stamps + no-store proved insufficient at the edge: the user's
browser still received old shell.js/shell.css through Cloudflare while
HTML/API stayed fresh — consistent with a zone config that strips query
strings from cache keys and/or a Cache Rule overriding origin headers
(no CF API creds available to inspect/purge). PATH-based versioning
defeats any such config: a new URL path is always a new cache key.

- New route `/assets/<stamp>/<name>` for shell.js / shell.css /
  adapter.js / diagram-plot.js — the stamp segment is a cache key only,
  ignored for resolution. diagram-plot.js prefers the slug-local copy
  (the fork live content renders with), falling back to the skill dir.
  Legacy bare routes (/shell.js …) kept for compatibility.
- _v2_serve_root rewrites shell.css/shell.js refs to
  `<public_base_path>/assets/<mtime>/…`; _v2_serve_content injects
  adapter.js and rewrites diagram-plot.js the same way. no-store
  retained on all .js/.css responses.
- Verified at origin (production-mirroring instance): refs present,
  versioned paths serve byte-identical current files with no-store,
  legacy routes intact; Playwright smoke green via /schema prefix AND
  bare root; full regression suite 22/22.

## v2.9 ER-diagram geometry repair (2026-07-13, user: "schema tab not scrollable" + "right side cut off")

Both complaints were ONE geometry bug in the extracted content docs, not
staleness (delivery was edge-verified good by then). v4-2's own
`body.er-tab-wide .canvas-wrapper{max-width:none}` was designed for the
pre-extraction app shell where #canvas-area was a viewport-sized
overflow:auto box the user could h-scroll. Post-extraction the wrapper
chain (flex child of body, min-width:auto) stretches to the ER SVG's
fixed 2440px, NOTHING in the chain h-scrolls, and body overflow-x:hidden
clips the right ~1500px with no user-input path to reach it (measured:
#er-container clientW==scrollW==2440, horizontal wheel scrollLeft stayed
0, doc scrollWidth 2684 vs 880 window).

- adapter.js `ensureGeometryFixStyle()`: clamps .canvas-wrapper /
  .canvas-area / .er-container back to their parents (max-width 100% /
  100vw, min-width 0) so the containers' own overflow:auto engages.
  After: #er-container clientW 636 / scrollW 2440 → real horizontal
  scrollbar, wheel scrolls both axes (scrollLeft 800 measured), page
  overflow eliminated (docScrollW == window). Docs without these
  classes: no-op.
- Exhaustive per-tab wheel sweep: 48/48 OK (12 tabs × v4-2+v4-6 ×
  1440×900+1280×800). Full regression 23/23 incl. new R19 (ER container
  scrollable both axes, right side reachable).
