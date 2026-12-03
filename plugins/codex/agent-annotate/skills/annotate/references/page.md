# Page format

Author page.md with built-in Markdown; `annotate new --example` prints a complete example. Do not copy servers or styles into the project.

Publish page and cards together with `annotate publish SLUG --from page.md`: annotate picks the next version (one past every shown or staged one) and numbers new cards. `annotate publish SLUG --from part.md --section Results` replaces one `##` section (matched by heading or `s:results`) of the newest version; a part without its own `##` keeps the heading, and other sections stay as they are with their open questions. A part file needs only its own pictures. `--stage` stages without showing; `annotate publish SLUG --version vN` shows a staged version. Failed checks or cards leave the previous version visible and print one `not live: … · fix: …` line. A shown version cannot be rewritten, republished or extended with `annotate ask`.

## Document

Names: one stable `current.meta.json.name` per page, seeded from the first document title; only `new --title` or `publish --title` renames it, never Markdown `title`, version labels or Plan titles.
Use sentence case and proper nouns: **Agent Annotate** for the project; `agent-annotate` for package/repository IDs.
Slugs are route/CLI identities, never display names: lowercase ASCII kebab-case from the initial name; `-YYYYMMDD` only for separate dated reports/events; preserve existing URLs.
Parent page references derive the target's name; omit duplicate labels. Keep `page.md`, `source/vN.md`, `versions/vN.html`.

Front matter accepts `title`, `label` and, rarely, `version`. A requested full-plan review also uses `full_plan: true` and `other_files_required: none` (or the file list); retain the complete plan in later versions (`--section` does this).

````markdown
---
title: Checkout
label: Design review
---

kpi: 12 | checks passed | ok

## Scope

The proposed checkout keeps the receipt visible.

| Item | Status |
| --- | --- |
| Receipt | Verified |

```details
Test evidence
Twelve checks passed. [Run log](https://example.com/checks).
```

![Current receipt](shots/receipt.png)
````

KPI states: `ok`, `warn`, `bad`. A details fence's first line is its summary. Image paths are relative to page.md; supported local PNG/JPEG/GIF/WebP assets are copied into the page. URLs and SVG images are refused. Captions come from alt text. Compare accepts repeated current/proposed pairs for a flow, optional `title`, and optional `layout: side|stack|auto`. Use matching crops: by default phone/portrait pairs sit side by side, current first, and desktop/landscape pairs stack.

Anchors derive from content: heading `## Scope` → `s:scope`, a nested `### Detail` → `s:scope:detail`, its first paragraph → `s:scope:p1`, table row → `tbl:scope:row:receipt`, image → `fig:current-receipt`, compare title → `cmp:checkout`. Inspect the generated HTML anchor registry if unsure; keep anchors stable across versions.

Tables: at most 5 columns. Column 1 is a short row label (at most 4 words). Numbers, dates, states and codes get their own short columns; a cell of up to 12 characters stays on one line, up to 24 wraps to two. Long prose goes in one column, the last; two prose columns means sections or a list instead.

## Cards

One `ask` fence per card, placed after the block it asks about. The first line is the question; plain lines before the options are context. `+ Label: consequence` marks the recommended option (at most one), `- Label: consequence` the others; the option ID is the label in kebab-case. Optional trailing lines: `see:` with one or more anchors (default: the enclosing section), `impact: low|medium|high`, `blocking: yes`, and `catalog: yes` only when the card approves a plan or design, which files the answer under Plans > Approved plans. Every cited anchor must exist in this version; a card cannot cite itself, and bulk approvals are refused. Cards render after their last evidence target, so put the sections that carry open questions first and completed work or supporting detail after.

Older JSON `cards` fences and `annotate ask SLUG --from cards.json` still work; each refusal prints its fix.

Only the reviewer confirms. What each kind of card shows:

| Kind | The card shows |
| --- | --- |
| Approve work | The work at real size beside the last version; the reviewer's checks ticked, with proof; what was not touched; every platform it changes |
| Allow an action | What happens, where, to whom; undoable or not; what was checked; the real render if others see it; whether the goal is met |
| Agent or Mac rule | Numbers before and after; what it affects; the script or tool it builds on |
| Product behaviour | Who meets it and when; the screen; the reviewer's rules that apply; the consequence |
| Fact or step | Why only the reviewer can; the exact step and its time; what the record says; Done and Problem |
| Pick a version | Every option side by side at one scale, today's first |
| Plan | The goal in the reviewer's words; today against the plan; cost in tokens, money and time; how we'll know it worked |

Brief a worker by kind of work:

| Work | Brief |
| --- | --- |
| Visual, or sent back as the wrong thing | Full: goal in the reviewer's words; out of scope; done means (checks plus a reference); proof of every check before the reviewer sees it |
| Behaviour, plan, wording, agent rule | Five lines: goal, rulings that apply, out of scope, 2–3 checks, what goes to the reviewer |
| Fact, single step, approved action | None |

## Project progress and links

Persistent project modules are independent of review versions. A `project` fence or `annotate project SLUG --from project.json` updates them; omitting the fence preserves them.

Progress statuses: `todo`, `in_progress`, `done`, `blocked`; optional `failed_count` records repeated failures. Links use `{label,url,description?}`; notes modules use `{text}` items. Keep module IDs stable and use verified HTTP(S) links without credentials. Publish independent plans with `annotate plan SLUG rollout --from plan.md --section tracking|approved|reference`: tracking for lists the reviewer asked you to keep current, approved for plans the reviewer approved, reference (the default, listed last) for agent material. Library copy uses `annotate copy SLUG --from copy.json`; read a proposed block with `annotate copy SLUG --block ID`.

Milestones (what the reviewer wants followed through; a marked card arrives as `Track as a milestone: #N …`): `annotate milestone SLUG ID --status --update --next` (`--card N` if marked; update ≤20 words, next ≤12; `--done-when` once, `--target` if real). Never count tasks. `annotate milestone SLUG` lists them.

Answer files: an answer lists each attached file's path and URL; open the path, or `curl -fO` its URL from another Mac.