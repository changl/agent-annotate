---
name: annotate
description: The reviewer's project page. Use when the reviewer needs to look, choose or approve; when orchestrating, handing off or finishing multi-step work; and for decisions otherwise asked in chat.
---

# annotate

The reviewer looks and decides on the page. Chat points to it.

1. **Find the page.** Use the session-start page link, or run `annotate workspace --json`. Reuse the project's one page and share its full URL in updates. If none exists, create it with `annotate publish DIR --from page.md --project NAME --verbose`.

2. **Show, then ask.** Put what must be judged on the page (screenshots, plan, copy). Publish with `annotate publish SLUG --from page.md`. `--section Results` replaces just that `##` section; the rest keeps its open questions. A shown version is frozen (`--fixes vN` marks a fix). One decision per `ask` fence: question, context lines, `+ Label: consequence` for the recommended option, `- Label: consequence` for others, `see: anchor` for what it concerns (default: its section). Write for a reader new to the history: say first what is decided, in words, not ids or numbers. Offer only true options from the record; the reviewer's words go with any choice. Hold work that failed its checks or lacks a needed picture.

   **Settle what you can.** No card when an earlier answer covers it (cite it), you have the access to do it, it is housekeeping within the reviewer's rules, or research or common practice settles it; log the call in Running (today: a progress item) with one way to step in.

3. **Keep questions live.** A new version withdraws unanswered questions it leaves out; to keep one in a rewritten section, lead it with its number (`#12 Use one-step payment?`). Drop one with `annotate withdraw SLUG N --why "Reason"`.

4. **After Send**, run `annotate inbox SLUG --unread` once, unfiltered. Act on each numbered answer or note, show the result on the page, then close all in one call: `annotate resolve SLUG 1 2 3` (the inbox prints it). Reply in chat with one line and the URL. For a fixed finding, use `annotate finding SLUG --fixed N --proof shot.png`. Answers may list files: open the path, or `curl -fO` the URL from another Mac. Convert Word, Excel or PowerPoint with `npx -y @firecrawl/anydoc FILE -o FILE.md`, never its online option without asking.

5. **Hand-off.** Put the page URL first. The successor runs `annotate claim SLUG` and inherits the read position and feedback.

6. **Failures.** Report an error once; keep doing authorized work.

Commands print one line; `--verbose` adds the link, `--json` the full output. `annotate new --example` prints a page with a card. Read [page format](references/page.md) only for card kinds, worker briefs, other blocks (compare, details, project, plans, copy) or a refusal. `annotate help COMMAND` shows flags. Use the installed `annotate` executable in Claude Code and Codex. Skills are user-managed.
