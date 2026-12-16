//native
// Windmill f/ops/backlog_watch (Chang, 2026-11-26: "alert and surface ... queues that are building up and not
// getting addressed"). Every 10 min (the host feed's own interval; agent-annotate-0ko) on the light worker that serves
// the native tags, so a full python queue cannot hold the watch back.
// Mails Chang when a problem lasts two checks, listing only new, returning or changed problems (one Orca run's unread
// mail is one problem), every 6 h while a problem other than unread mail lasts, and once when all is clear.
// No AI. Off: disable schedule f/ops/backlog_watch.
// Also mails the first line of each new failure of our own scheduled jobs (OURS) at once, so our alerts do not
// depend on FLD's f/ops/job_failed_notice (agent-annotate-anw5).
// Sends from changbot@agentmail.to only; never from an FLD account or Chang's Gmail (Chang, 2026-11-30).
const STATE = "f/ops/backlog_watch_state";
const HOST = "f/ops/host_backlog"; // scripts/host_backlog.py on the M1 Max: page Sends and Orca queues Docker cannot see
const KEY = "f/ops/agentmail_changbot"; // AgentMail key of changbot@agentmail.to, copied from FLD Supabase Vault "agentmail"
const FROM = "changbot@agentmail.to";
const TO = "changl@gmail.com";
export const OURS = ["u/chang/mac_daily_update", "u/chang/windmill_weekly_update", // schedule paths
  "f/ops/offmac_backup_daily", "f/ops/offmac_backup_weekly"];
export const LIMITS = { waitMin: 5, runMin: 60, failStreak: 3, confirmChecks: 2, remindHours: 6, hostQuietMin: 30 };

type Job = { id: string; script_path?: string; running: boolean; scheduled_for: string; started_at?: string | null };
type Run = { success: boolean; canceled?: boolean };
// failed: per OURS schedule, the ids of its newest failed root runs already seen (mailed, or recorded at first sight)
// open: incidents mailed this episode and their risks; covered: the present items of open incidents;
// reminded: when each open incident was last mailed (new, changed or reminder)
type State = { seen?: Record<string, number>; mailed?: string[]; open?: Record<string, string[]>; covered?: string[];
  reminded?: Record<string, number>; mail_at?: number; failed?: Record<string, unknown> };

// A full worker pool shows as waiting work; the job token may not read workers/list (403), so no pool check.
export function problems(queue: Job[], runs: Record<string, Run[]>, now: number) {
  const out: Record<string, string> = {};
  const age = (t: string) => (now - Date.parse(t)) / 60000;
  const waiting: Record<string, number[]> = {};
  for (const j of queue) {
    if (!j.running && age(j.scheduled_for) > LIMITS.waitMin) (waiting[j.script_path ?? "?"] ??= []).push(age(j.scheduled_for));
    if (j.running && j.started_at && age(j.started_at) > LIMITS.runMin)
      out[`long:${j.id}`] = `${j.script_path} has been running ${Math.round(age(j.started_at))} min`;
  }
  for (const [path, ages] of Object.entries(waiting))
    out[`wait:${path}`] = `${path}: ${ages.length} waiting for a worker, the oldest ${Math.round(Math.max(...ages))} min`;
  for (const [schedule, last] of Object.entries(runs)) {
    const done = last.filter((r) => !r.canceled).slice(0, LIMITS.failStreak);
    if (done.length === LIMITS.failStreak && done.every((r) => !r.success))
      out[`fail:${schedule}`] = `${schedule}: its last ${LIMITS.failStreak} runs failed`;
  }
  return out;
}

export function hostProblems(raw: unknown, now: number): Record<string, string> {
  let host: { at?: string; problems?: Record<string, string> } = {};
  try { host = (typeof raw === "string" ? JSON.parse(raw) : raw) ?? {}; } catch { /* unreadable reads as quiet */ }
  const quiet = host.at ? Math.round((now - Date.parse(host.at)) / 60000) : NaN;
  if (!(quiet <= LIMITS.hostQuietMin)) // a missing or unreadable time counts as quiet too
    return { "host:quiet": `The M1Max host check (page Sends, Orca mail) has not reported for ${Number.isNaN(quiet) ? "an unknown number of" : quiet} min` };
  return host.problems ?? {};
}

// While an input is unreadable its open incidents are unknown, not clear: hold them so they are not mailed again.
const ORCA_KINDS = ["unread", "question", "worker"];
const HOST_KINDS = [...ORCA_KINDS, "send", "busy", "quiet", "reach", "windmill", "orca", "macs"];
const HELD: Record<string, string[]> = { "host:quiet": HOST_KINDS, "orca:unreadable": ORCA_KINDS, "macs:unreadable": ["busy", "quiet", "reach"] };

// One Run's unread mail is one incident, by the Run id host_backlog.py puts last (its shown title is cut to 70
// characters and can be shared). A line without the id, every question and every worker stay their own incident.
export function incidentOf(key: string, text: string) {
  const run = key.startsWith("unread:") ? /\(Run (run_[A-Za-z0-9_-]+)\)$/.exec(text)?.[1] : undefined;
  return run === undefined ? key : `unread:${run}`;
}

// open: each incident mailed in its current episode, with the risks (item text without numbers or details) it showed.
export function decide(state: State, current: Record<string, string>, now: number) {
  const seen: Record<string, number> = {};
  for (const k of Object.keys(current)) seen[k] = (state.seen?.[k] ?? 0) + 1;
  const confirmed = Object.keys(current).filter((k) => seen[k] >= LIMITS.confirmChecks).sort();
  const groups: Record<string, string[]> = {};
  for (const k of Object.keys(current).sort()) (groups[incidentOf(k, current[k])] ??= []).push(k);
  const risks = (id: string) => [...new Set(groups[id].filter((k) => confirmed.includes(k))
    .map((k) => current[k].replace(/".*?"/, "").replace(/\d+/g, "#").split(/ \(|;/)[0]))].sort(); // run names hold " ("
  const ids = Object.keys(groups).filter((id) => risks(id).length);
  // A state saved before incidents existed: what it mailed and is still present counts as mailed.
  const before: Record<string, string[]> = state.open ?? Object.fromEntries((state.mailed ?? [])
    .filter((k) => k in current).map((k) => [incidentOf(k, current[k]), risks(incidentOf(k, current[k]))]));
  const held = Object.keys(current).flatMap((k) => HELD[k] ?? []);
  const open: Record<string, string[]> = {};
  for (const [id, r] of Object.entries(before)) if (groups[id] || held.includes(id.split(":")[0])) open[id] = r;
  // An incident made of items an open incident already covered last check is the same news under a new grouping
  // (the host check starts sending Run ids after this watcher is live): no new mail for it.
  const covered = new Set(state.covered ?? []);
  for (const id of ids) if (!(id in open) && groups[id].some((k) => covered.has(k))) open[id] = risks(id);
  const fresh = ids.filter((id) => !(id in open)); // new, or back after it cleared
  const changed = ids.filter((id) => id in open && risks(id).some((r) => !open[id].includes(r)));
  for (const id of [...fresh, ...changed]) open[id] = [...new Set([...(open[id] ?? []), ...risks(id)])].sort();
  // Routine unread mail gets no reminder: it is the coordinator's to read, and was mailed once. Questions, escalations
  // and everything else are reminded every remindHours from their own last mail, so newer mail cannot hold one back.
  const routine = (id: string) => groups[id].every((k) => k.startsWith("unread:") && !/\((a worker's question|an escalation)\)$/.test(current[k]));
  const last = (id: string) => state.reminded?.[id] ?? state.mail_at ?? 0;
  const due = ids.filter((id) => !routine(id) && !fresh.includes(id) && !changed.includes(id)
    && now - last(id) >= LIMITS.remindHours * 3600e3);
  const sentNow = new Set([...fresh, ...changed, ...due]);
  const reminded = Object.fromEntries(Object.keys(open).map((id) => [id, sentNow.has(id) ? now : last(id)]));
  const mailed = confirmed.length ? confirmed.filter((k) => incidentOf(k, current[k]) in open) : state.mailed ?? [];
  const coveredNow = Object.keys(current).filter((k) => incidentOf(k, current[k]) in open);
  if (sentNow.size) {
    const block = (id: string, tag?: string) => groups[id].map((k, i) => i ? `  - ${current[k]}` : `- ${current[k]}${tag ? ` (${tag})` : ""}`);
    const lines = [...fresh.flatMap((id) => block(id, "new")), ...changed.flatMap((id) => block(id, "changed")),
      ...due.flatMap((id) => block(id, fresh.length || changed.length ? "still open" : undefined))];
    const n = fresh.length + changed.length;
    const others = Object.keys(open).length - sentNow.size;
    const subject = n ? `Work is piling up: ${n} new or changed problem${n > 1 ? "s" : ""}`
      : `Work is piling up: ${due.length} problem${due.length > 1 ? "s" : ""} still open`;
    const body = [`Found ${new Date(now).toISOString()}:`, ...lines,
      ...(others < 1 ? [] : [`Also still open and mailed before: ${others} problem${others > 1 ? "s" : ""}.`]), "",
      `Windmill: waiting means queued over ${LIMITS.waitMin} min past its start time; long means running over ${LIMITS.runMin} min.`,
      "Pages and Orca: a Send, a coordinator's mail or a worker's question untouched for 30 min, or a worker Orca marks stuck.",
      "Macs: one at 80% CPU or memory or more, or load 2.5 per core or more, for 30 min.",
      "One mail per new, returning or changed problem; more unread mail to a coordinator already mailed is not mailed again.",
      `A reminder every ${LIMITS.remindHours} h for each problem other than routine unread mail; one mail when clear.`,
      "Sent by Windmill f/ops/backlog_watch every 10 min (no AI)."].join("\n");
    return { next: { seen, mailed: confirmed, open, covered: coveredNow, reminded, mail_at: now }, mail: { subject, body } };
  }
  // Clear only when nothing at all is waiting, not while a new problem is still being confirmed.
  if (!Object.keys(current).length && (state.mailed?.length || Object.keys(before).length))
    return { next: { seen, mailed: [], open: {}, covered: [], reminded: {}, mail_at: state.mail_at },
             mail: { subject: "Queues and Macs are clear again", body: `Clear at ${new Date(now).toISOString()}.\n\nSent by Windmill f/ops/backlog_watch.` } };
  return { next: { seen, mailed, open, covered: coveredNow, reminded, mail_at: state.mail_at }, mail: null };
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
  const cut = (s: string) => (s.length > 120 ? s.slice(0, 119) + "…" : s);
  return { subject: cut(lines[0].line), // a Tailscale key notice is line one of the Mac check's error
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
  const send = async (mail: { subject: string; body: string }) => {
    const key = await call(`w/${ws}/variables/get_value/${KEY}`);
    const r = await fetch(`https://api.agentmail.to/v0/inboxes/${encodeURIComponent(FROM)}/messages/send`, { method: "POST",
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify({ to: [TO], subject: mail.subject, text: mail.body, labels: ["backlog-watch"] }) });
    if (!r.ok) throw new Error(`agentmail HTTP ${r.status}`);
    return ((await r.json().catch(() => null))?.message_id ?? "accepted, unreadable reply") as string; // sent: never retry
  };
  if (dry_run && test_mail) throw new Error("dry_run and test_mail together: pick one");
  if (test_mail) // a manual run's proof that the mail path works; touches no state
    return { message_id: await send({ subject: "Test: Windmill alerts now come from changbot@agentmail.to",
      body: "One test mail from Windmill f/ops/backlog_watch (no AI). Backlog and job-failure alerts now send from changbot@agentmail.to." }) };
  const now = Date.now();
  // shortcut: first 100 queued jobs only; page through if the queue ever holds more than 100.
  const [queue, schedules] = await Promise.all([call(`w/${ws}/jobs/queue/list?per_page=100`),
    call(`w/${ws}/schedules/list?per_page=100`)]);
  const runs = Object.fromEntries(await Promise.all(schedules.filter((s: any) => s.enabled).map(async (s: any) =>
    [s.path, await call(`w/${ws}/jobs/completed/list?schedule_path=${encodeURIComponent(s.path)}&per_page=${LIMITS.failStreak + 7}`)])));
  let host: unknown = null;
  try { host = await call(`w/${ws}/variables/get_value/${HOST}`); } catch { /* missing reads as quiet */ }
  const current: Record<string, string> = { ...problems(queue, runs, now), ...hostProblems(host, now) };
  for (const p of OURS.filter((p) => !schedules.some((s: any) => s.path === p))) // renamed or deleted: say so
    current[`missing:${p}`] = `Schedule ${p} is gone, so its failures are no longer mailed (f/ops/backlog_watch OURS)`;
  // Failed root runs of our schedules, enabled or not; a job of a disabled schedule can still be run by hand.
  const failedRuns = Object.fromEntries(await Promise.all(OURS.map(async (p) => [p, await call(
    `w/${ws}/jobs/completed/list?schedule_path=${encodeURIComponent(p)}&success=false&has_null_parent=true&per_page=${FAILED_WINDOW}`)])));
  let state: State = {};
  let exists = true;
  try { state = JSON.parse(await call(`w/${ws}/variables/get_value/${STATE}`)); } catch { exists = false; }
  const decided = decide(state, current, now);
  const fails = newFailures(failedRuns, state.failed);
  const next: State = { ...decided.next, failed: fails.failed };
  let mail = decided.mail;
  if (fails.out.length) {
    const site = (process.env.BASE_URL || "").replace(/\/$/, "");
    mail = failureMail(await Promise.all(fails.out.map(async (f) => {
      let line = "its error could not be read; open the run";
      try {
        const job = await call(`w/${ws}/jobs_u/get/${f.id}`);
        let error = job?.result?.error ?? job?.result;
        if (error?.error) error = error.error;
        line = String(error?.message ?? error ?? "").split("\n")[0].trim() || "no error message";
      } catch { /* one unreadable job must not hold back the other alerts */ }
      return { schedule: f.schedule, line, url: `${site}/run/${f.id}?workspace=${ws}` };
    })), mail);
  }
  if (dry_run) return { current, mail, next };
  const save = async (value: State) => {
    await (exists ? call(`w/${ws}/variables/update/${STATE}`, { value: JSON.stringify(value) })
      : call(`w/${ws}/variables/create`, { path: STATE, value: JSON.stringify(value), is_secret: false,
          description: "f/ops/backlog_watch: checks each problem has lasted, and what was already mailed" }));
    exists = true;
  };
  // shortcut: a save that applies but loses its reply, or a failed rollback below, drops that one mail; and two runs at
  // once could mail twice. Only the 10-min schedule runs it (manual runs are test_mail or dry_run, which save nothing);
  // add a pending-mail queue if alerts are ever found missing.
  await save(next); // before the mail: if saving fails, no mail goes out (a failed send is retried, see below)
  let message_id: string | null = null;
  if (mail) {
    try {
      message_id = await send(mail);
    } catch (e) {
      // retry the mail next check. A dropped connection after AgentMail accepted it mails twice: chosen over losing an
      // alert (the send API has no idempotency key).
      await save({ ...next, mailed: state.mailed ?? [], open: state.open, covered: state.covered, reminded: state.reminded,
        mail_at: state.mail_at, failed: state.failed ?? fails.failed });
      throw e;
    }
  }
  return { current, mailed: mail?.subject ?? null, message_id };
}
