# Agent Annotate

One project page for progress, feedback, and decisions across Claude Code and Codex sessions. Agents build the project; annotate records meaningful results and choices.

## Project workflow

1. Run `annotate workspace --json` once. Reuse its directory and URL across sessions and worktrees. Select an existing main page with `workspace --select PROJECT/SLUG`; post into Review, Library, Findings, or Plans on that page.
2. Share the full URL in the first project response and every update/feedback request. Tailscale Funnel is the default. No new Cloudflare routes.
3. Update only for a meaningful result, changed blocker, or required decision. Batch related changes; one sentence per item, ideally under 30 words. Identical progress data is a no-op.
4. Continue authorized work. Routine tests, repeated failures, and annotate upkeep do not create approval requests or feedback rounds.
5. After **Send**, read the submitted answers once and act. A successor claims the same page; the server owns Orca delivery.

```sh
annotate publish reviews/workspace --from page.md --project my-project
annotate publish my-project/workspace --from results.md --section Results
annotate project my-project/workspace --from project.json
annotate inbox my-project/workspace --unread
annotate resolve my-project/workspace 1 2 3
annotate cards my-project/workspace --category findings --json
annotate board my-project/workspace
annotate board my-project/workspace --settle sort-other:my-bead "keep blocked: needs a device"
annotate ask my-project/workspace --from cards.json --category findings --set design --json
annotate finding my-project/workspace --fixed 11 --proof evidence.png --note "Verified" --json
annotate plan my-project/workspace rollout --from plan.md --title "Rollout" --json
annotate library my-project/workspace --from copy.json --json
```

Write commands print one line without the page link (`v2 live · 3 cards #1–#3`); `--verbose` adds the link and `--json` prints everything. `inbox` prints one line per answer and the `resolve` line that closes them. Questions are plain-text ```` ```ask ```` fences in the Markdown (see the skill's page reference); annotate numbers them and picks the next version, and `--section NAME` replaces one `##` section while the rest keeps its open questions. A failed publish prints one `not live: … · fix: …` line and leaves the previous version visible. JSON `cards` fences and `ask --from cards.json` still work. Ordinary progress needs no version or full-plan metadata. Requested full-plan reviews preserve the current plan and prior feedback.

`annotate board SLUG` runs the board check on the current turn and lists durable follow-ups; `--settle KEY "verdict"` records judgement without checking again. It only reports the two guarded fixes; they apply only with `ANNOTATE_BOARD_APPLY=1`, because bead writes belong to the hourly cleaner. Hooks read stored items only, and no board timer runs. Page pins, dry runs and receipts are described in [routine scripts](docs/routine-scripts.md#board-judgement-on-turns-annotate-board).

Each page owns one stable display name in `current.meta.json.name`; set or rename it with `new --title` or `publish --title`. Without an explicit name, the initial document title seeds it; later Markdown titles describe revisions. Page links, receipts, workspace JSON and session-start notices use that name. The header and browser tab title prefer project branding (`project.json.title`), then the stable page name. Use sentence case, preserving proper nouns such as **Agent Annotate**; `agent-annotate` is the package/repository identifier. New directory slugs use lowercase ASCII kebab-case from the initial name; reserve `-YYYYMMDD` for separate dated reports/events, and preserve existing routes. Parent page references derive names from their targets; see [naming and migration](docs/page-names.md).

## Review interface

Review holds document feedback; Library holds formatted copy; Findings holds fix/keep decisions; Plans holds independently versioned plans. Documents lists the project's other pages once, by name, and its supporting links, and History revisits published documents and submitted rounds. Categories appear when data is available; legacy pages without category data keep Review and declared tabs. `project.issue_links` maps issue ids from any tracker to URLs and makes them clickable. `project.board` (`url`, `project`, optional `label`, `prefix` and `dir`) adds a header link to the project's board with its ready count before the arrow (`bd ready --json` in `dir`, or in the directory Bead Me Up Scotty lists for `project`; cached, never delaying the page) and a summary of Backlog, Ready, In progress and Blocked on hover or tap, and ids with the board's prefix, such as `agent-annotate-w6e.4`, open that issue on the board.

Every decision supports a choice and any number of your own **notes**: adding a note never replaces an earlier one, each can be edited (and deleted while unsent), and changing the choice keeps them. A card answered only in words has notes and no choice. Each of your items shows Pending until Send and Sent after it. Choices are never preselected. Your own unsent comments can be edited or deleted; code blocks wrap and have a copy button. **Send** submits one durable round across categories, including proposed Library revisions and reopened findings. Drafts, decisions, numbering, and history survive refreshes and handoffs.

Library shows formatted current text with WYSIWYG revisions and immutable history. Import with `annotate library PROJECT/SLUG --from copy.json --json` (`copy` remains equivalent). Blocks accept optional group, where, number, status, alternatives, question_comment_id, and held_note; top-level groups define order. Proposed changes keep current copy intact and wait for the shared Send.

Mark findings fixed only with proof. `finding --fixed N` accepts repeated `--proof URL|FILE` and an optional note. Files must resolve inside the caller cwd and stay within the 10 MiB attachment limit; they are copied to the page attachments directory. Chang can reopen with an explanation; fix history stays intact. Filter `cards` and `inbox` with `--category review|library|findings|plans`.

`plan SLUG PLAN_ID --from plan.md|plan.html` appends an independent plan revision, optionally with `--title` and `--label`. Markdown uses the renderer and anchors from `new`; Review stays on its current version.

A second page requires `--exception "REASON"`, explicitly requested by the orchestrator. Its reason and parent are recorded, and the main page lists it by name, with the reason, in the rail's Documents tab. `--standalone` remains an alias with reason `standalone`.

MCP exposes `mark_finding_fixed`, `list_cards`, and `read_inbox`; card, inbox, and comment reads support category filters. CLI category commands support `--json`.

The UI uses [daisyUI](https://github.com/saadeghi/daisyui), with stock `dark` as default and `light` for day mode. Theme CSS and the Quill editor are bundled locally. `ui/package-lock.json` pins build dependencies; `npm ci` and `npm run build` in `ui/` rebuild the packaged asset. Reviewers need neither Node nor a CDN.

Owner labels show available Orca group/project/worktree/terminal names and the terminal handle. Routing still validates the current terminal incarnation and provider process.

## Install and operate

Python 3.11+, uv, Node for publish-time JavaScript checks, and an authenticated Tailscale installation with Funnel enabled. Runtime ownership locks require macOS/Linux.

From a tested checkout:

```sh
uv tool install '.[mcp]'
annotate doctor
```

Use the installed executable if another tool owns `annotate` on PATH. System Python does not inherit uv's tool environment. Skills are user-managed and separate from runtime updates; install or sync only on explicit request. Both provider skills have the same contract. The Codex plugin uses the installed CLI and includes its references.

`annotate workspace --select PROJECT/SLUG` adds the current repository (all clones and worktrees) or non-Git folder (including nested paths) to that page. Select again from each additional repo or folder. If pages overlap, their latest selection, publication, ownership change, or page edit decides which appears. Unlisted repos stay silent.

`install-skill` registers a local-only SessionStart notice for its provider; `doctor` checks registration without changing settings. The notice shows the full share URL and count waiting on the reviewer. Codex 0.162 supports native `~/.codex/hooks.json` hooks, requires review in `/hooks`, and runs SessionStart at the first turn rather than the empty opening prompt. Passive version notices check only this session's page and effective skill; `doctor --versions` audits the whole installation.

Funnel publishes one exact path, preserving other routes. A private share link grants page review access; its fragment key becomes a secure page-scoped cookie. Tailnet users retain Tailscale identity. Keep the full printed URL when sharing. Public route failures stop publication; localhost is never substituted. Cloudflare adapters are retained only for existing deployments.

### Google sign-in (off until configured)

Funnel pages can ask for a Google account instead of a share link. It stays off, and pages behave exactly as above, until a page server starts with all four of these, kept in Infisical under `/projects/agentannotate`:

- `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET`: a Google "Web application" OAuth client, scopes `openid email profile`, redirect URL `https://m1max.tail2b8ab9.ts.net/annotate/auth/callback`.
- `ANNOTATE_SESSION_KEY`: a random key that signs the 30-day sign-in cookie. Changing it signs everyone out.
- `ANNOTATE_OWNER_EMAIL`: the owner's Google email (not a secret). The owner sees every project and needs no members entry, so a broken members list never locks them out.

To turn it on, first map the Funnel path `/annotate/auth` to any running page server's `http://127.0.0.1:<port>/annotate/auth`, then add a `[signin]` table to `projects.toml` and restart the page servers. Each server then reads the four values from Infisical itself at start, so publish, `annotate revive`, launchd and rollout restarts all keep sign-in on, and nothing is written to disk. Values already in the environment (say, under `infisical run --path /projects/agentannotate -- annotate ...`) win. If the mapped server stops, new sign-ins wait and existing cookies keep working.

```toml
[signin]
keychain_service = "wm-test-infisical"   # login-keychain item holding {"clientId", "clientSecret"}
keychain_account = "wm-test-pipeline"    # of a read-only Infisical machine identity
project_id       = "<Infisical project id>"
environment      = "dev"
path             = "/projects/agentannotate"
```

While Infisical is unreachable (say, just after boot) a server keeps share links working and retries every minute.

Everyone else who may sign in is set in `members.json` beside `projects.toml`. The file holds no secrets.

```sh
annotate member add guest@gmail.com PROJECT    # one project (required); repeat for more
annotate member remove guest@gmail.com PROJECT # or no project: remove them entirely
annotate member list
```

A signed-in person with no access to a project sees "not shared with you". Removing a member takes effect on their next request. `#review=` links keep working for one release as the way back in. Local agent calls and tailnet ports never ask anyone to sign in.

State defaults remain `~/.claude/annotate-state` and `~/.claude/annotate-bus`; environment overrides support isolated development. Runtime updates preserve owners, routes, ports, and feedback. No scheduled reports, automatic skill updates, or agent-owned monitors are needed for normal project work.

## Reference and validation

[Page format](src/agent_annotate/skills/claude/references/page.md), [commands](docs/skill-commands.md), [interaction contract](docs/interaction-contract.md), [architecture](docs/architecture.md), [telemetry and evaluation](docs/telemetry-and-eval.md).

Development: install `.[dev,browser,mcp]` into a venv, then run `pytest` and `ruff check src tests`. Tests isolate machine state. Tests that start Chrome, Chromium or WebKit skip unless `ANNOTATE_BROWSER_TESTS=1`; CI sets it. Run them on the M1 Max 16, never the M5 Max: `ssh m1max16`, then `ANNOTATE_BROWSER_TESTS=1 python scripts/ci.py --full --local` in a synced checkout. Public pages require a separate real Funnel/reviewer check.

MIT. See [LICENSE](LICENSE) and [SECURITY.md](SECURITY.md).
