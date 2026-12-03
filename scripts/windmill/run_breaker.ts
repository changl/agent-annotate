//native
// Windmill f/ops/run_breaker (Chang, 2026-12-03: "a breaker that disables a flow/schedule that passes N runs per hour
// and mails Chang"). Every 5 min on the light worker. No AI. Off: disable schedule f/ops/run_breaker.
// Counts root runs per script or flow path in the last hour. A path over its limit trips once: its enabled schedules
// are disabled, or for a path with no schedule (webhook-started, like f/uat/on_merge) its name goes into variable
// f/ops/run_breaker_off, which that flow's own first step checks. One mail per trip from changbot@agentmail.to;
// f/ops/backlog_watch repeats trips and over-limit counts from f/ops/run_breaker_state in its mail.
// live=false (dry run) mails and records what it would do and changes nothing else.
const STATE = "f/ops/run_breaker_state";
const OFF = "f/ops/run_breaker_off";
const KEY = "f/ops/agentmail_changbot";
const FROM = "changbot@agentmail.to";
const TO = "changl@gmail.com";
// Mail only, never switched off: the watchers themselves and FLD's live alerts.
export const NEVER_DISABLE = ["f/ops/run_breaker", "f/ops/backlog_watch", "f/ops/job_failed_notice",
  "f/fld_ops/down_alert", "f/fld_ops/alert_watch"];
// Runs per hour, from 2026-11-30 to 12-03 counts. on_merge: under 5 an hour normally, 12 an hour in the Nov 27 - Dec 1
// loop. host/step: two hourly schedules plus manual runs, at most 6 an hour.
export const LIMITS: Record<string, number> = { "f/uat/on_merge": 8, "f/host/step": 12 };
export const UNSCHEDULED = 8; // a path with no enabled schedule; the busiest ran 2 an hour
export const TRIP_HOURS = 24; // a trip stays in the backlog mail this long, or until it trips again

type Job = { script_path?: string | null; created_at: string };
type Schedule = { path: string; script_path: string; schedule: string; enabled: boolean };
type Trip = { at: number; count: number; limit: number; action: string; undo: string };
export type State = { at?: number; live?: boolean; over?: Record<string, { count: number; limit: number }>;
  tripped?: Record<string, Trip> };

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

export function decide(jobs: Job[], schedules: Schedule[], state: State, now: number, live: boolean) {
  const tripped = Object.fromEntries(Object.entries(state.tripped ?? {}).filter(([, t]) => now - t.at < TRIP_HOURS * 3600e3));
  const counts: Record<string, number> = {};
  for (const j of jobs) {
    const at = Date.parse(j.created_at);
    // after a trip only newer runs count, so a re-enabled schedule is not switched off again at once
    if (j.script_path && now - at <= 3600e3 && at > (tripped[j.script_path]?.at ?? 0))
      counts[j.script_path] = (counts[j.script_path] ?? 0) + 1;
  }
  const over: Record<string, { count: number; limit: number }> = {};
  const trips: { path: string; disable: string[]; block: boolean; trip: Trip }[] = [];
  for (const [path, count] of Object.entries(counts)) {
    const limit = limitFor(path, schedules);
    if (count <= limit) continue;
    over[path] = { count, limit };
    const disable = schedules.filter((s) => s.enabled && s.script_path === path).map((s) => s.path);
    const never = NEVER_DISABLE.includes(path);
    const block = !never && !disable.length;
    const would = live ? "" : "dry run, would have ";
    const action = never ? "mail only (never switched off)"
      : disable.length ? `${would}disabled schedule ${disable.join(", ")}` : `${would}blocked new runs via variable ${OFF}`;
    const undo = never ? "nothing to undo"
      : disable.length ? disable.map((s) => `re-enable: Windmill > Schedules > ${s} > Enable`).join("; ")
      : `re-allow: delete the "${path}" key from variable ${OFF}; only flows that check it stop (f/uat/on_merge)`;
    const trip = { at: now, count, limit, action, undo };
    tripped[path] = trip;
    trips.push({ path, disable: never || !live ? [] : disable, block: block && live, trip });
  }
  const mail = trips.length ? {
    subject: `Run breaker: ${trips.map((t) => `${t.path} ran ${t.trip.count} times in an hour`).join("; ")}`.slice(0, 120),
    body: [...trips.flatMap((t) => [`${t.path}: ${t.trip.count} root runs in the last hour, limit ${t.trip.limit}.`,
      `  Done: ${t.trip.action}.`, `  To undo: ${t.trip.undo}.`, ""]),
      "Limits: 3x a path's scheduled rate (at least 6 an hour), 8 for a path with no schedule, f/uat/on_merge 8, f/host/step 12.",
      "Sent by Windmill f/ops/run_breaker every 5 min (no AI). Off: disable schedule f/ops/run_breaker."].join("\n"),
  } : null;
  return { next: { at: now, live, over, tripped } as State, trips, mail };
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
  const since = new Date(now - 3600e3).toISOString();
  const jobs: Job[] = [];
  // shortcut: 20 pages of 100 (2,000 root runs an hour, ~110 normally); a bigger flood still trips, counted low.
  for (let page = 1; page <= 20; page++) {
    const rows = await call(`jobs/list?has_null_parent=true&job_kinds=script,flow&per_page=100&page=${page}&created_after=${encodeURIComponent(since)}`);
    jobs.push(...rows);
    if (rows.length < 100) break;
  }
  const schedules: Schedule[] = await call("schedules/list?per_page=100");
  const state: State | null = await readVar(STATE);
  const result = decide(jobs, schedules, state ?? {}, now, live);
  if (dry_run) return result;
  for (const t of result.trips) for (const s of t.disable) await call(`schedules/setenabled/${s}`, { enabled: false });
  const blocks = result.trips.filter((t) => t.block);
  if (blocks.length) {
    const off = await readVar(OFF);
    await writeVar(OFF, { ...(off ?? {}), ...Object.fromEntries(blocks.map((t) => [t.path, { at: new Date(now).toISOString(), count: t.trip.count }])) },
      off !== null, "f/ops/run_breaker: flows named here stop at their first step; delete a key to re-allow it");
  }
  await writeVar(STATE, result.next, state !== null, "f/ops/run_breaker: last check, paths over their limit, recent trips");
  let message_id: string | null = null;
  if (result.mail) {
    const key = await call(`variables/get_value/${KEY}`);
    const r = await fetch(`https://api.agentmail.to/v0/inboxes/${encodeURIComponent(FROM)}/messages/send`, { method: "POST",
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify({ to: [TO], subject: result.mail.subject, text: result.mail.body, labels: ["run-breaker"] }) });
    if (!r.ok) throw new Error(`agentmail HTTP ${r.status}`); // the trip is saved: backlog_watch still shows it
    message_id = (await r.json().catch(() => null))?.message_id ?? "accepted, unreadable reply";
  }
  return { live, over: result.next.over, trips: result.trips.map((t) => t.path), message_id };
}
