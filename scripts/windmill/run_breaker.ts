//native
// Windmill f/ops/run_breaker (Chang, 2026-12-03: "a breaker that disables a flow/schedule that passes N runs per hour
// and mails Chang"). Every 5 min on the light worker. No AI. Off: disable schedule f/ops/run_breaker.
// Counts root runs in the last hour per schedule (a schedule's own runs) and, for runs with no schedule (webhook,
// manual, API), per script or flow path. A schedule over its limit is disabled, that schedule only. Runs with no
// schedule are mailed, not stopped: Windmill cannot stop a caller. Only f/uat/on_merge has a stop, and only when one
// identical request repeats (the Nov 27 - Dec 1 loop): its name goes into variable f/ops/run_breaker_off, which that
// flow's first step checks, so later runs skip their work (Windmill still creates them).
// Each trip is saved to f/ops/run_breaker_state before and after its action and mailed once from changbot@agentmail.to;
// f/ops/backlog_watch repeats every trip of the last 24 h from that state.
// live=false (the default) only reads: it returns what it would do and writes and mails nothing.
const STATE = "f/ops/run_breaker_state";
const OFF = "f/ops/run_breaker_off";
const KEY = "f/ops/agentmail_changbot";
const FROM = "changbot@agentmail.to";
const TO = "changl@gmail.com";
// Mail only, never switched off: the watchers themselves and FLD's live alerts.
export const NEVER_DISABLE = ["f/ops/run_breaker", "f/ops/backlog_watch", "f/ops/job_failed_notice",
  "f/fld_ops/down_alert", "f/fld_ops/alert_watch"];
// Runs per hour with no schedule, from 2026-11-30 to 12-03 counts. on_merge: under 5 an hour normally, 12 an hour in
// the Nov 27 - Dec 1 loop. host/step: up to 4 webhook runs an hour besides its two hourly schedules.
export const LIMITS: Record<string, number> = { "f/uat/on_merge": 8, "f/host/step": 12 };
export const UNSCHEDULED = 8; // a path's runs with no schedule; the busiest ran 2 an hour
// Paths whose first step reads f/ops/run_breaker_off (FLD fld-uat PR 17); every other unscheduled path is mail only.
export const GATED = ["f/uat/on_merge"];
export const TRIP_HOURS = 24; // a trip stays in the state, and so in the backlog mail, this long

type Job = { id?: string; script_path?: string | null; schedule_path?: string | null; created_at: string; args?: unknown };
type Schedule = { path: string; script_path: string; schedule: string; enabled: boolean };
// status: "planned" until main acts, then "done" or "failed: <error>"; a saved "started" means the result is unknown.
export type Trip = { id: string; key: string; at: number; count: number; limit: number; action: string; undo: string;
  status: string };
export type State = { at?: number; live?: boolean; over?: Record<string, { count: number; limit: number }>; trips?: Trip[] };
type Plan = { path: string; disable?: string; gate?: boolean; trip: Trip };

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

// key: "schedule:<schedule path>" for a schedule's runs, else the script or flow path.
export function limitFor(key: string, schedules: Schedule[]) {
  if (!key.startsWith("schedule:")) return LIMITS[key] ?? UNSCHEDULED;
  const s = schedules.find((x) => x.path === key.slice(9));
  return s ? Math.max(6, Math.ceil(3 * perHour(s.schedule))) : UNSCHEDULED;
}

export function decide(jobs: Job[], schedules: Schedule[], state: State, now: number, live: boolean) {
  // Only a live state counts (a dry run saves nothing; an older dry state must not hold back a live trip).
  const kept = state.live ? (state.trips ?? []).filter((t) => now - t.at < TRIP_HOURS * 3600e3) : [];
  const since: Record<string, number> = {};
  for (const t of kept) since[t.key] = Math.max(since[t.key] ?? 0, t.at);
  const groups: Record<string, { path: string; rows: Job[] }> = {};
  for (const j of jobs) {
    if (!j.script_path) continue;
    const key = j.schedule_path ? `schedule:${j.schedule_path}` : j.script_path;
    const at = Date.parse(j.created_at);
    // after a trip only newer runs count, so a re-enabled schedule is not switched off again at once
    if (now - at <= 3600e3 && at > (since[key] ?? 0)) (groups[key] ??= { path: j.script_path, rows: [] }).rows.push(j);
  }
  const over: Record<string, { count: number; limit: number }> = {};
  const plans: Plan[] = [];
  for (const [key, { path, rows }] of Object.entries(groups)) {
    const limit = limitFor(key, schedules);
    const count = rows.length;
    if (count <= limit) continue;
    over[key] = { count, limit };
    const schedule = key.startsWith("schedule:") ? key.slice(9) : undefined;
    const never = NEVER_DISABLE.includes(path);
    // A repeat is one identical request; a run whose arguments were not read counts as its own request.
    const repeats = Math.max(...Object.values(rows.reduce((n: Record<string, number>, j, i) => {
      const k = j.args === undefined ? `?${i}` : JSON.stringify(j.args);
      n[k] = (n[k] ?? 0) + 1;
      return n;
    }, {})));
    const gate = !never && !schedule && GATED.includes(path) && repeats > limit;
    const plan: Plan = { path, disable: !never && schedule ? schedule : undefined, gate, trip: { id: `${key}@${new Date(now).toISOString()}`,
      key, at: now, count, limit, status: "planned",
      action: never ? "mail only (never switched off)"
        : schedule ? `disabled schedule ${schedule} (runs ${path})`
        : gate ? `named ${path} in variable ${OFF}: its first step skips the work of later runs; Windmill still creates them`
        : `mail only: Windmill cannot stop runs that have no schedule${GATED.includes(path) ? `; not one request repeating (at most ${repeats} identical)` : ""}`,
      undo: never || (!schedule && !gate) ? "nothing to undo"
        : schedule ? `re-enable: Windmill > Schedules > ${schedule} > Enable`
        : `re-allow: delete the "${path}" key from variable ${OFF}` } };
    plans.push(plan);
  }
  return { next: { at: now, live, over, trips: [...kept, ...plans.map((p) => p.trip)] } as State, trips: plans, mail: mailFor(plans) };
}

export function mailFor(plans: Plan[]) {
  if (!plans.length) return null;
  const name = (p: Plan) => (p.disable ? `schedule ${p.disable}` : p.trip.key.startsWith("schedule:") ? p.trip.key.slice(9) : p.path);
  return {
    subject: `Run breaker: ${plans.map((p) => `${name(p)} ran ${p.trip.count} times in an hour`).join("; ")}`.slice(0, 120),
    body: [...plans.flatMap((p) => [`${name(p)}: ${p.trip.count} root runs in the last hour, limit ${p.trip.limit}.`,
      `  ${p.trip.status === "done" ? "Done" : p.trip.status === "planned" ? "Dry run, would have" : `Not done (${p.trip.status})`}: ${p.trip.action}.`,
      `  To undo: ${p.trip.undo}.`, ""]),
      "Limits: a schedule's own runs over 3x its rate (at least 6 an hour); runs with no schedule over 8 a path, f/uat/on_merge 8, f/host/step 12.",
      "Sent by Windmill f/ops/run_breaker every 5 min (no AI). Off: disable schedule f/ops/run_breaker."].join("\n"),
  };
}

export async function main(live: boolean = false) {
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
  // The list leaves out arguments; read them only for a gated path over its limit.
  // shortcut: the newest 50 runs per gated path; a repeat loop fills them, so read more only if a loop is missed.
  for (const path of GATED) {
    const rows = jobs.filter((j) => j.script_path === path && !j.schedule_path && j.id);
    if (rows.length > limitFor(path, [])) for (const j of rows.slice(0, 50)) {
      try { j.args = (await call(`jobs_u/get/${j.id}`))?.args ?? null; } catch { /* unread: counts as its own request */ }
    }
  }
  const schedules: Schedule[] = await call("schedules/list?per_page=100");
  const state: State | null = await readVar(STATE);
  const result = decide(jobs, schedules, state ?? {}, now, live);
  if (!live) return { live, over: result.next.over, trips: result.trips.map((t) => t.trip), mail: result.mail };
  let exists = state !== null;
  const save = async () => {
    await writeVar(STATE, result.next, exists, "f/ops/run_breaker: last check, paths over their limit, trips of the last 24 h");
    exists = true;
  };
  if (!result.trips.length) { await save(); return { live, over: result.next.over, trips: [], message_id: null }; }
  // Each trip is saved before and after its action, so a later failure cannot hide one already done.
  for (const t of result.trips) t.trip.status = t.disable || t.gate ? "started, result unknown: check it by hand" : "done";
  await save();
  const failed: string[] = [];
  for (const t of result.trips) {
    if (!t.disable && !t.gate) continue;
    try {
      if (t.disable) await call(`schedules/setenabled/${t.disable}`, { enabled: false });
      if (t.gate) {
        const off = await readVar(OFF);
        await writeVar(OFF, { ...(off ?? {}), [t.path]: { at: new Date(now).toISOString(), count: t.trip.count } },
          off !== null, "f/ops/run_breaker: flows named here skip their work at their first step; delete a key to re-allow it");
      }
      t.trip.status = "done";
    } catch (e) {
      t.trip.status = `failed: ${(e as Error).message}`;
      failed.push(`${t.trip.key}: ${(e as Error).message}`);
    }
    await save();
  }
  const mail = mailFor(result.trips)!;
  const key = await call(`variables/get_value/${KEY}`);
  const r = await fetch(`https://api.agentmail.to/v0/inboxes/${encodeURIComponent(FROM)}/messages/send`, { method: "POST",
    headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
    body: JSON.stringify({ to: [TO], subject: mail.subject, text: mail.body, labels: ["run-breaker"] }) });
  if (!r.ok) throw new Error(`agentmail HTTP ${r.status}`); // the trips are saved: backlog_watch still shows them
  const message_id = (await r.json().catch(() => null))?.message_id ?? "accepted, unreadable reply";
  if (failed.length) throw new Error(`run breaker actions failed (mailed, saved): ${failed.join("; ")}`);
  return { live, over: result.next.over, trips: result.trips.map((t) => t.trip.id), message_id };
}
