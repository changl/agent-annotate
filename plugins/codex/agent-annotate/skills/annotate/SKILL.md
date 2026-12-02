---
name: annotate
description: The reviewer's project page. Use when the reviewer needs to look, choose or approve; when orchestrating, handing off or finishing multi-step work; and for decisions otherwise asked in chat.
---

# annotate

The reviewer looks and decides on the page. Chat points to it.

1. **Find the page.** Use the session-start link or `annotate workspace --json`. Reuse the project's one page; share its full URL in updates. None yet: `annotate publish DIR --from page.md --project NAME --verbose`.

2. **Show, then ask.** Put what must be judged on the page (screenshots, plan, copy): `annotate publish SLUG --from page.md`. `--section Results` replaces just that `##` section; the rest keeps its questions. A shown version is frozen (`--fixes vN` marks a fix). One decision per `ask` fence: question, context lines, `+ Label: consequence` recommended, `- Label: consequence` others, `see: anchor` for what it concerns (default: its section). For a newcomer, say first what is decided, in words, not ids or numbers. Offer only true options from the record; the reviewer's words go with any choice. Hold work that failed checks or lacks a needed picture.

   **Settle what you can.** No card when an earlier answer covers it (cite it), you have access to do it, it is housekeeping within the reviewer's rules, or research or common practice settles it; log the call as a progress item with one way to step in.

   **Milestones** (what the reviewer wants followed through): `annotate milestone SLUG ID --status --update --next` (`--card N` if marked; update ≤20 words, next ≤12; `--done-when` once, `--target` if real). Never count tasks.

3. **Keep questions live.** A new version withdraws unanswered questions it leaves out; to keep one in a rewritten section, lead it with its number (`#12 …`). Drop one: `annotate withdraw SLUG N --why "Reason"`.

4. **After Send**, run `annotate inbox SLUG --unread` once, unfiltered. Act on each numbered answer or note, show the result on the page, then close all at once: `annotate resolve SLUG 1 2 3`. Reply in chat: one line and the URL. Fixed finding: `annotate finding SLUG --fixed N --proof shot.png`. Answer files: open the path, or `curl -fO` its URL from another Mac.

5. **Hand-off.** Put the page URL first. The successor runs `annotate claim SLUG`, inheriting the read position and feedback.

6. **Failures.** Report an error once; keep doing authorized work.

Commands print one line (`--verbose`: link; `--json`: all). `annotate new --example` prints a sample. Read [page format](references/page.md) only for card kinds, worker briefs, other blocks (compare, details, project, plans, copy) or refusals. `annotate help COMMAND` shows flags. Use the installed `annotate` in Claude Code and Codex. Skills are user-managed.
