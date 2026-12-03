//native
// Windmill f/ops/run_breaker (Chang, 2026-12-03: "a breaker that disables a flow/schedule that passes N runs per hour
// and mails Chang"). Every 5 min on the light worker. No AI. Off: disable schedule f/ops/run_breaker.
// Counts root runs per script or flow path in the last hour. A path over its limit trips once and mails. It disables
// only those of its schedules whose own runs pass 3x their rate. Extra webhook or manual runs are mail only, except on
// a path whose first step checks variable f/ops/run_breaker_off (today f/uat/on_merge): its name goes into that key.
// Each applied block stays in f/ops/run_breaker_state "active", and so on the backlog mail, until someone undoes it.
// f/ops/backlog_watch repeats trips, blocks and over-limit counts from that state in its mail.
// live=false (dry run) mails and records what it would do and changes nothing else.
const STATE = "f/ops/run_breaker_state";
const OFF = "f/ops/run_breaker_off";
const KEY = "f/ops/agentmail_changbot";
const FROM = "changbot@agentmail.to";
const TO = "changl@gmail.com";
// Mail only, never switched off: the watchers themselves, FLD's live alerts, and paths whose extra runs are agents'
// webhook work with no guard step (host/step, offmac_backup), whose schedules must keep running.
export const NEVER_DISABLE = ["f/ops/run_breaker", "f/ops/backlog_watch", "f/ops/job_failed_notice",
  "f/fld_ops/down_alert", "f/fld_ops/alert_watch", "f/host/step", "f/ops/offmac_backup"];
export const GUARDED = ["f/uat/on_merge"]; // flows whose first step stops when their key is in f/ops/run_breaker_off
// Runs per hour. on_merge: under 5 an hour normally, 12 an hour in the Nov 27 - Dec 1 loop.
// host/step (mail only): two hourly schedules plus agents' webhook work, up to 21 in a sliding hour (Nov 27 - Dec 3).
export const LIMITS: Record<string, number> = { "f/uat/on_merge": 8, "f/host/step": 24 };
export const UNSCHEDULED = 8; // a path with no enabled schedule; the busiest ran 2 an hour
export const TRIP_HOURS = 24; // a trip stays in the backlog mail this long, or until it trips again
const PER_PAGE = 100;
const MAX_READS = 30; // 3,000 root runs an hour; ~110 normally

type Job = { id?: string; type?: string; script_path?: string | null; schedule_path?: string | null; created_at: string };
type Schedule = { path: string; script_path: string; schedule: string; enabled: boolean };
type Trip = { at: number; count: number; limit: number; action: string; undo: string };
type Block = { at: number; path: string; action: string; undo: string }; // keyed by schedule path, or flow path for OFF
export type State = { at?: number; live?: boolean; complete?: boolean; over?: Record<string, { count: number; limit: number }>;
  tripped?: Record<string, Trip>; active?: Record<string, Block> };

// Most firings in one hour of a 6-field cron (sec min hour dom mon dow); hour and day fields only gate whole hours.
export function perHour(cron: string) {
  const count = (field: string, size: number) => field.split(",").reduce((n, part) => {
    const [range, step] = part.split("/");
    const [a, b] = range === "*" ? [0, size - 1] : range.split("-").map(Number);
    const end = b ?? (step ? size - 1 : a);
    return n + Math.floor((end - a) / Number(step ?? 1)) + 1;
  }, 0);
  const [sec, min] = cron.trim().split(/\s+/);
  return count(sec, 60) * count(min, 60);
}

export function limitFor(path: string, schedules: Schedule[]) {
  if (LIMITS[path]) return LIMITS[path];
  const rate = schedules.filter((s) => s.enabled && s.script_path === path).reduce((n, s) => n + perHour(s.schedule), 0);
  return rate ? Math.max(6, Math.ceil(3 * rate)) : UNSCHEDULED;
}

// All root runs created in [since, until]. Windmill 1.894 jobs/list ignores `page`, and returns up to per_page queued
// plus up to per_page completed rows, newest first; so walk a created_before cursor down and dedupe by id.
// complete=false: the scan hit its read cap or stopped moving, so counts may be low; the caller must not act on them.
export async function scan(call: (path: string) => Promise<Job[]>, since: string, until: string, maxReads = MAX_READS,
  perPage = PER_PAGE) {
  const seen = new Map<string, Job>();
  let before = until;
  for (let read = 0; read < maxReads; read++) {
    const rows = await call(`jobs/list?has_null_parent=true&job_kinds=script,flow,singlestepflow&per_page=${perPage}` +
      `&created_after=${encodeURIComponent(since)}&created_before=${encodeURIComponent(before)}`);
    const size = seen.size;
    for (const r of rows) seen.set(r.id ?? `${r.script_path}@${r.created_at}`, r);
    // a kind that filled its page may have older rows; a kind that did not is complete for the window
    const full = ["QueuedJob", "CompletedJob"].map((t) => rows.filter((r) => r.type === t))
      .filter((rs) => rs.length >= perPage);
    if (!full.length) return { jobs: [...seen.values()], complete: true };
    if (seen.size === size) break; // a read added no new id: stuck on one timestamp
    const oldest = full.map((rs) => rs.reduce((m, r) => (Date.parse(r.created_at) < Date.parse(m) ? r.created_at : m), rs[0].created_at));
    before = oldest.reduce((m, t) => (Date.parse(t) > Date.parse(m) ? t : m));
  }
  return { jobs: [...seen.values()], complete: false };
}

// off: the f/ops/run_breaker_off value (null when the variable does not exist, undefined when not read).
export function decide(jobs: Job[], schedules: Schedule[], state: State, now: number, live: boolean,
  { off, complete = true }: { off?: Record<string, unknown> | null; complete?: boolean } = {}) {
  const tripped = Object.fromEntries(Object.entries(state.tripped ?? {}).filter(([, t]) => now - t.at < TRIP_HOURS * 3600e3));
  // an applied block stays until it is undone: its OFF key deleted or its schedule enabled again (or deleted)
  const active = Object.fromEntries(Object.entries(state.active ?? {}).filter(([key]) =>
    GUARDED.includes(key) ? off === undefined || (off ?? {})[key] !== undefined
      : schedules.find((s) => s.path === key)?.enabled === false));
  const counts: Record<string, number> = {};
  const own: Record<string, number> = {}; // runs per schedule path
  for (const j of jobs) {
    const at = Date.parse(j.created_at);
    // after a trip only newer runs count, so a re-enabled schedule is not switched off again at once
    if (!j.script_path || at > now || now - at > 3600e3 || at <= (tripped[j.script_path]?.at ?? 0)) continue;
    counts[j.script_path] = (counts[j.script_path] ?? 0) + 1;
    if (j.schedule_path) own[j.schedule_path] = (own[j.schedule_path] ?? 0) + 1;
  }
  const over: Record<string, { count: number; limit: number }> = {};
  const trips: { path: string; scheduled: number; disable: string[]; block: boolean; trip: Trip }[] = [];
  for (const [path, count] of Object.entries(counts)) {
    const limit = limitFor(path, schedules);
    if (count <= limit) continue;
    over[path] = { count, limit };
    const mine = schedules.filter((s) => s.enabled && s.script_path === path);
    const scheduled = mine.reduce((n, s) => n + (own[s.path] ?? 0), 0);
    const act = complete && !NEVER_DISABLE.includes(path);
    const disable = act ? mine.filter((s) => (own[s.path] ?? 0) > 3 * perHour(s.schedule)).map((s) => s.path) : [];
    const block = act && !disable.length && GUARDED.includes(path);
    const would = live ? "" : "dry run, would have ";
    const action = !complete ? "mail only (the job scan hit its read cap, so counts may be low)"
      : !act ? "mail only (never switched off)"
      : disable.length ? `${would}disabled schedule ${disable.join(", ")}`
      : block ? `${would}blocked new runs via variable ${OFF}`
      : "mail only (the extra runs are webhook or manual, and this path has no breaker step)";
    const undo = disable.length ? disable.map((s) => `re-enable: Windmill > Schedules > ${s} > Enable`).join("; ")
      : block ? `re-allow: delete the "${path}" key from variable ${OFF}; only flows that check it stop (f/uat/on_merge)`
      : "nothing to undo";
    const trip = { at: now, count, limit, action, undo };
    tripped[path] = trip;
    if (live) {
      for (const s of disable) active[s] = { at: now, path, action: `disabled schedule ${s}`, undo: `re-enable: Windmill > Schedules > ${s} > Enable` };
      if (block) active[path] = { at: now, path, action, undo };
    }
    trips.push({ path, scheduled, disable: live ? disable : [], block: block && live, trip });
  }
  const mail = trips.length ? {
    subject: `Run breaker: ${trips.map((t) => `${t.path} ran ${t.trip.count} times in an hour`).join("; ")}`.slice(0, 120),
    body: [...trips.flatMap((t) => [`${t.path}: ${t.trip.count} root runs in the last hour (${t.scheduled} from its schedules), limit ${t.trip.limit}.`,
      `  Done: ${t.trip.action}.`, `  To undo: ${t.trip.undo}.`, ""]),
      "Limits: 3x a path's scheduled rate (at least 6 an hour), 8 for a path with no schedule, f/uat/on_merge 8, f/host/step 24.",
      "A schedule is disabled only when its own runs pass 3x its rate; webhook or manual excess is mail only, except f/uat/on_merge.",
      "Sent by Windmill f/ops/run_breaker every 5 min (no AI). Off: disable schedule f/ops/run_breaker."].join("\n"),
  } : null;
  return { next: { at: now, live, complete, over, tripped, active } as State, trips, mail };
}

export async function main(live: boolean = false, dry_run: boolean = false) {
  const ws = process.env.WM_WORKSPACE;
  const base = (process.env.BASE_INTERNAL_URL || process.env.BASE_URL || "").replace(/\/$/, "") + `/api/w/${ws}/`;
  const call = async (path: string, body?: unknown) => {
    const r = await fetch(base + path, { method: body === undefined ? "GET" : "POST",
      headers: { Authorization: `Bearer ${process.env.WM_TOKEN}`, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(30_000) });
    if (!r.ok) throw new Error(`${path.split("?")[0]}: HTTP ${r.status}`);
    const text = await r.text();
    try { return JSON.parse(text); } catch { return text; }
  };
  const readVar = async (path: string) => { try { return JSON.parse(await call(`variables/get_value/${path}`)); } catch { return null; } };
  const writeVar = async (path: string, value: unknown, exists: boolean, description: string) =>
    exists ? call(`variables/update/${path}`, { value: JSON.stringify(value) })
      : call("variables/create", { path, value: JSON.stringify(value), is_secret: false, description });
  const now = Date.now();
  const { jobs, complete } = await scan(call, new Date(now - 3600e3).toISOString(), new Date(now).toISOString());
  const schedules: Schedule[] = await call("schedules/list?per_page=100");
  const state: State | null = await readVar(STATE);
  let off: Record<string, unknown> | null = null; // missing reads as nothing blocked; any other read error stops the run
  try { off = JSON.parse(await call(`variables/get_value/${OFF}`)); } catch (e) { if (!String(e).includes("HTTP 404")) throw e; }
  const result = decide(jobs, schedules, state ?? {}, now, live, { off, complete });
  if (dry_run) return result;
  // Record each block as it is applied, so a failure part way still leaves the earlier ones on the backlog mail.
  const active = { ...result.next.active };
  for (const t of result.trips) for (const k of [...t.disable, ...(t.block ? [t.path] : [])]) delete active[k];
  let saved = state !== null;
  const save = async () => {
    await writeVar(STATE, { ...result.next, active }, saved, "f/ops/run_breaker: last check, paths over their limit, recent trips, blocks still on");
    saved = true;
  };
  await save();
  for (const t of result.trips) {
    for (const s of t.disable) {
      await call(`schedules/setenabled/${s}`, { enabled: false });
      active[s] = result.next.active![s];
      await save();
    }
    if (t.block) {
      const value = { ...(off ?? {}), [t.path]: { at: new Date(now).toISOString(), count: t.trip.count } };
      await writeVar(OFF, value, off !== null, "f/ops/run_breaker: flows named here stop at their first step; delete a key to re-allow it");
      off = value;
      active[t.path] = result.next.active![t.path];
      await save();
    }
  }
  let message_id: string | null = null;
  if (result.mail) {
    const key = await call(`variables/get_value/${KEY}`);
    const r = await fetch(`https://api.agentmail.to/v0/inboxes/${encodeURIComponent(FROM)}/messages/send`, { method: "POST",
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify({ to: [TO], subject: result.mail.subject, text: result.mail.body, labels: ["run-breaker"] }) });
    if (!r.ok) throw new Error(`agentmail HTTP ${r.status}`); // the trip is saved: backlog_watch still shows it
    message_id = (await r.json().catch(() => null))?.message_id ?? "accepted, unreadable reply";
  }
  return { live, complete, over: result.next.over, trips: result.trips.map((t) => t.path), active: Object.keys(active), message_id };
}
