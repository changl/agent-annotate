//native
// Windmill f/ops/backlog_watch (Chang, 2026-11-26: "alert and surface ... queues that are building up and not
// getting addressed"). Every 10 min (the host feed's own interval; agent-annotate-0ko) on the light worker that serves
// the native tags, so a full python queue cannot hold the watch back.
// Mails Chang each unread Send of his and each permission prompt once, when it has lasted two checks, and nothing when
// it clears. scripts/host_backlog.py finds them; it sends every other problem to its lead itself.
// No AI. Off: disable schedule f/ops/backlog_watch.
// Also mails the first line of each new failure of our own scheduled jobs (OURS) at once, so our alerts do not
// depend on FLD's f/ops/job_failed_notice (agent-annotate-anw5).
// Sends from changbot@agentmail.to only; never from an FLD account or Chang's Gmail (Chang, 2026-11-30).
const STATE = "f/ops/backlog_watch_state";
const HOST = "f/ops/host_backlog"; // written by scripts/host_backlog.py on the M1 Max
const KEY = "f/ops/agentmail_changbot"; // AgentMail key of changbot@agentmail.to, copied from FLD Supabase Vault "agentmail"
const FROM = "changbot@agentmail.to";
const TO = "changl@gmail.com";
export const OURS = ["u/chang/mac_daily_update", "u/chang/windmill_weekly_update", // schedule paths
  "f/ops/offmac_backup_daily", "f/ops/offmac_backup_weekly"];
const CHECKS = 2, MAX_SENDS = 3, QUIET_MIN = 30;

type Host = { at?: string; problems: Record<string, string>; left_out?: number }; // left_out: open ones it had no room for
// problems: true once AgentMail accepted its mail, else the checks that saw it (up to CHECKS) plus the sends whose answer
// was lost. At CHECKS + MAX_SENDS it is not sent again. quiet: checks the host has been silent.
// failed: per OURS schedule, the ids of its newest failed root runs already mailed, or recorded at first sight.
// tries: sends of the failed runs not in it yet whose answer was lost.
type State = { problems?: Record<string, number | true>; quiet?: number; failed?: Record<string, unknown>; tries?: number };
const chang = (k: string) => /^(send|permission):/.test(k); // as chang() in host_backlog.py
// the problem that says the read that shows k failed: then k is unseen, not solved
const source = (k: string) => (k.startsWith("send:") ? k.replace(/^send:(.*)#.*$/, "page:$1") : "orca:unreadable");
const due = (p: number | true) => typeof p === "number" && p >= CHECKS && p < CHECKS + MAX_SENDS;

// What the host check reported, or in words how long it has been silent.
export function hostReport(raw: unknown, now: number): Host | string {
  let host: Partial<Host> = {};
  try { host = (typeof raw === "string" ? JSON.parse(raw) : raw) ?? {}; } catch { /* unreadable reads as quiet */ }
  const quiet = host.at ? Math.round((now - Date.parse(host.at)) / 60000) : NaN;
  const whole = typeof host.problems === "object" && host.problems && !Array.isArray(host.problems);
  // a missing, unreadable or future time (over two clocks' difference), or a report without its problems, is quiet too
  if (!whole || !(quiet >= -10 && quiet <= QUIET_MIN))
    return `The M1Max host check has not reported for ${quiet >= 0 ? quiet : "an unknown number of"} min: no alert reaches a lead, and Chang's Sends are not checked`;
  return host as Host;
}

const iso = (now: number) => new Date(now).toISOString();
const cut = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

// Always within what a Windmill variable holds: those the host cannot show now, last in the list, go first.
// Open ones always fit, because the host's own report has the same limit and holds their texts too.
const ROOM = 15_040; // variable.value is varchar(15040)
function stored(state: State): string {
  const kept = Object.entries(state.problems ?? {});
  for (;; kept.pop()) {
    const value = JSON.stringify({ ...state, problems: Object.fromEntries(kept) });
    if (value.length <= ROOM || !kept.length) return value;
  }
}

// One check: the problems to store, and the mail that is due. Anything saved that is not Chang's, or in an older form, is
// dropped: the host finds it again.
export function decide(state: State, host: Host | string, now: number) {
  const current = typeof host === "string" ? {} : host.problems;
  const unseen = (k: string) => typeof host === "string" || !!host.left_out || source(k) in current;
  const saved = Object.entries(state.problems ?? {}).filter(([k, p]) => chang(k) && (p === true || p > 0));
  const old = Object.fromEntries(saved), problems: Record<string, number | true> = {};
  for (const k of Object.keys(current).filter(chang)) {
    const p = old[k] ?? 0;
    problems[k] = p === true || p >= CHECKS ? p : p + 1;
  }
  for (const [k, p] of saved) if (!(k in current) && unseen(k)) problems[k] = p;
  const waiting = Object.keys(problems).filter((k) => k in current && due(problems[k])).sort();
  if (!waiting.length) return { problems, waiting, mail: null };
  const mailed = Object.values(problems).filter((p) => p === true).length;
  return { problems, waiting, mail: { subject: `Work is piling up: ${waiting.length} new problem${waiting.length > 1 ? "s" : ""}`,
    body: [`Found ${iso(now)}:`, ...waiting.map((k) => `- ${current[k]}`),
      ...(mailed ? [`${mailed} mailed before and still open, not repeated here.`] : []), "",
      "Only a Send of yours no agent has read for 30 min, or a worker's permission prompt open for 60 min (its coordinator is reminded at 30).",
      "Each is mailed once. Every other problem goes to its lead in Orca.",
      "Sent by Windmill f/ops/backlog_watch every 10 min (no AI)."].join("\n") } };
}

// Failed root runs of our schedules (newest first, FAILED_WINDOW per schedule) not yet seen. A schedule seen for the
// first time is only recorded, so no old news is mailed.
export function newFailures(lists: Record<string, { id: string; canceled?: boolean }[]>, failed: Record<string, unknown> | undefined) {
  const out: { schedule: string; id: string }[] = [];
  const next: Record<string, string[]> = {};
  for (const schedule of OURS) {
    const ids = (lists[schedule] ?? []).filter((r) => !r.canceled).map((r) => r.id);
    const known = failed?.[schedule];
    if (Array.isArray(known)) out.push(...ids.filter((id) => !known.includes(id)).map((id) => ({ schedule, id })));
    // keep earlier ids too, so one that drops out of a shorter list and comes back is not mailed again
    next[schedule] = [...new Set([...ids, ...(Array.isArray(known) ? known : [])])].slice(0, 2 * FAILED_WINDOW);
  }
  return { out, failed: next };
}
// shortcut: 20 newest failed roots per schedule per check, canceled ones taking slots too; over 20 new ones between two
// successful checks would drop the oldest. Our schedules run at most daily; page the list if one ever runs often.
export const FAILED_WINDOW = 20;

export function failureMail(lines: { schedule: string; line: string; url: string }[], backlog: { subject: string; body: string } | null) {
  return { subject: cut(lines[0].line, 120), // a Tailscale key notice is line one of the Mac check's error
    body: [...lines.flatMap((f) => [`${f.schedule} failed: ${f.line}`, `  ${f.url}`, ""]),
      ...(backlog ? [backlog.subject, backlog.body] : ["Sent by Windmill f/ops/backlog_watch (no AI)."])].join("\n") };
}

export async function main(dry_run: boolean = false, test_mail: boolean = false) {
  const ws = process.env.WM_WORKSPACE;
  const base = (process.env.BASE_INTERNAL_URL || process.env.BASE_URL || "").replace(/\/$/, "") + "/api/";
  const call = async (path: string, body?: unknown) => {
    const r = await fetch(base + path, { method: body === undefined ? "GET" : "POST",
      headers: { Authorization: `Bearer ${process.env.WM_TOKEN}`, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(30_000) });
    if (!r.ok) throw new Error(`${path.split("?")[0]}: HTTP ${r.status}`);
    const text = await r.text();
    try { return JSON.parse(text); } catch { return text; }
  };
  let refused = false; // AgentMail did not take the mail; any other failure is a lost answer
  const send = async (mail: { subject: string; body: string }) => {
    refused = true;
    const key = await call(`w/${ws}/variables/get_value/${KEY}`);
    await fetch("https://api.agentmail.to/", { signal: AbortSignal.timeout(30_000) }); // any answer proves the network; none: not sent, not counted
    refused = false;
    const r = await fetch(`https://api.agentmail.to/v0/inboxes/${encodeURIComponent(FROM)}/messages/send`, { method: "POST",
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      redirect: "manual", // followed, it would fetch a page and count that as accepted
      body: JSON.stringify({ to: [TO], subject: mail.subject, text: mail.body, labels: ["backlog-watch"] }) });
    refused = !r.ok;
    if (refused) throw new Error(`agentmail HTTP ${r.status}`);
    const id = (await r.json().catch(() => null))?.message_id;
    return typeof id === "string" && !id.includes(key) ? id : "accepted, unreadable reply"; // sent: never retry
  };
  if (dry_run && test_mail) throw new Error("dry_run and test_mail together: pick one");
  if (test_mail) // a manual run's proof that the mail path works; touches no state
    return { message_id: await send({ subject: "Test: Windmill alerts now come from changbot@agentmail.to",
      body: "One test mail from Windmill f/ops/backlog_watch (no AI). Backlog and job-failure alerts now send from changbot@agentmail.to." }) };
  const now = Date.now();
  let raw: unknown = null;
  try { raw = await call(`w/${ws}/variables/get_value/${HOST}`); } catch { /* missing reads as quiet */ }
  const host = hostReport(raw, now);
  // Failed root runs of our schedules, enabled or not; a job of a disabled schedule can still be run by hand.
  const failedRuns = Object.fromEntries(await Promise.all(OURS.map(async (p) => [p, await call(
    `w/${ws}/jobs/completed/list?schedule_path=${encodeURIComponent(p)}&success=false&has_null_parent=true&per_page=${FAILED_WINDOW}`)])));
  let state: State = {};
  let exists = true;
  try { state = JSON.parse(await call(`w/${ws}/variables/get_value/${STATE}`)); } catch { exists = false; }
  const { problems, waiting, mail: backlog } = decide(state, host, now);
  const fails = newFailures(failedRuns, state.failed);
  const site = (process.env.BASE_URL || "").replace(/\/$/, "");
  const unsent = await Promise.all(fails.out.map(async (f) => {
    let line = "its error could not be read; open the run";
    try {
      const job = await call(`w/${ws}/jobs_u/get/${f.id}`);
      let error = job?.result?.error ?? job?.result;
      if (error?.error) error = error.error;
      line = String(error?.message ?? error ?? "").split("\n")[0].trim() || "no error message";
    } catch { /* one unreadable job must not hold back the other alerts */ }
    return { schedule: f.schedule, line, url: `${site}/run/${f.id}?workspace=${ws}` };
  }));
  const mail = unsent.length ? failureMail(unsent, backlog) : backlog;
  // Until their mail is accepted, new failed runs stay unknown, so the next check finds them again.
  // shortcut: one count for all failed runs waiting; a new one can get fewer than MAX_SENDS sends.
  const quiet = typeof host === "string" ? (state.quiet ?? 0) + 1 : undefined, tries = (state.tries ?? 0) + 1;
  const held = unsent.length ? { ...fails.failed, ...state.failed } : fails.failed;
  const marked = (to: (p: number) => number | true) => ({ ...problems, ...Object.fromEntries(waiting.map((k) => [k, to(problems[k] as number)])) });
  const before: State = { problems, quiet, failed: held, tries: unsent.length ? state.tries : undefined };
  const counted: State = { problems: marked((p) => p + 1), quiet, ...(unsent.length && tries < MAX_SENDS ? { failed: held, tries } : { failed: fails.failed }) };
  const accepted: State = { problems: marked(() => true), quiet, failed: fails.failed };
  if (dry_run) return { host, mail, next: before };
  const save = async (value: State) => {
    await (exists ? call(`w/${ws}/variables/update/${STATE}`, { value: stored(value) })
      : call(`w/${ws}/variables/create`, { path: STATE, value: stored(value), is_secret: false,
          description: "f/ops/backlog_watch: checks each problem has lasted, and what was already mailed" }));
    exists = true;
  };
  // The send is counted before it goes out, so a lost answer or a stopped run repeats a mail at most twice. A refused mail is
  // not counted and tried at every check. No save, no mail: the run fails and the next check tries again.
  // shortcut: two runs at once could mail twice. Only the 10-min schedule runs it (manual runs are test_mail or dry_run,
  // which save nothing).
  await save(mail ? counted : before);
  let message_id: string | null = null;
  if (mail) {
    try { message_id = await send(mail); } catch (e) { if (refused) await save(before); throw e; }
    await save(accepted);
  }
  // A silent host cannot send: this run fails, and f/ops/job_failed_notice tells the usage lead in Orca.
  if (typeof host === "string" && quiet! >= CHECKS) throw new Error(host);
  return { host, mailed: mail?.subject ?? null, message_id, unanswered: Object.keys(problems).filter((k) => problems[k] === CHECKS + MAX_SENDS) };
}
