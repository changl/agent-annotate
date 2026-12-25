//native
// Windmill f/ops/run_breaker (Chang, 2026-12-03: "a breaker that disables a flow/schedule that passes N runs per hour
// and mails Chang"). Every 5 min on the light worker. No AI. Off: disable schedule f/ops/run_breaker.
// Counts root runs in the last hour per schedule (a schedule's own runs since it was last edited, under its current
// target) and, for runs with no schedule (webhook, manual, API), per script or flow path. An enabled schedule over its
// limit is disabled, that schedule only. Runs with no schedule are mailed, not stopped: Windmill cannot stop a caller.
// Only f/uat/on_merge has a stop, and only when one identical request (not a stuck notice) repeats (the Nov 27 - Dec 1
// loop): its name goes into variable f/ops/run_breaker_off, which that flow's first step checks, so later runs skip
// their work (Windmill still creates them).
// Each stop is saved to f/ops/run_breaker_state before it is tried and after; a stop is never tried unsaved. Every trip
// is mailed from changbot@agentmail.to, and resent each check until a mail goes through; f/ops/backlog_watch repeats
// every trip of the last 24 h, and any not yet mailed, from that state.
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
type Schedule = { path: string; script_path: string; schedule: string; enabled: boolean; edited_at?: string };
// status: "planned" until main acts, then "done", "failed: <error>" or "not attempted..."; a saved "started" means the
// result is unknown. stop: a disable or gate. mailed: false until a run breaker mail carried it.
export type Trip = { id: string; key: string; at: number; count: number; limit: number; action: string; undo: string;
  status: string; stop?: boolean; mailed?: boolean };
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

// JSON with object keys sorted, so one request reads the same whatever its key order.
const canon = (v: unknown) => JSON.stringify(v, (_, x) => (x && typeof x === "object" && !Array.isArray(x)
  ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))) : x));

export function decide(jobs: Job[], schedules: Schedule[], state: State, now: number, live: boolean) {
  // Only a live state counts (a dry run saves nothing; an older dry state must not hold back a live trip).
  // A trip stays a day, and until a mail has carried it.
  const kept = state.live ? (state.trips ?? []).filter((t) => now - t.at < TRIP_HOURS * 3600e3 || t.mailed === false) : [];
  const acted: Record<string, number> = {};
  const last: Record<string, number> = {};
  for (const t of kept) {
    last[t.key] = Math.max(last[t.key] ?? 0, t.at);
    // only a stop that was done restarts the count; a failed or mail-only trip must not hide later runs
    if (t.stop && t.status === "done") acted[t.key] = Math.max(acted[t.key] ?? 0, t.at);
  }
  const groups: Record<string, { path: string; rows: Job[] }> = {};
  for (const j of jobs) {
    if (!j.script_path) continue;
    const key = j.schedule_path ? `schedule:${j.schedule_path}` : j.script_path;
    const at = Date.parse(j.created_at);
    // a schedule's runs count only under its current target and settings (a repointed or slowed schedule starts afresh)
    const s = j.schedule_path ? schedules.find((x) => x.path === j.schedule_path) : undefined;
    if (s && (s.script_path !== j.script_path || at <= Date.parse(s.edited_at ?? ""))) continue;
    // after a stop only newer runs count, so a re-enabled schedule is not switched off again at once
    if (now - at <= 3600e3 && at > (acted[key] ?? 0)) (groups[key] ??= { path: j.script_path, rows: [] }).rows.push(j);
  }
  const over: Record<string, { count: number; limit: number }> = {};
  const plans: Plan[] = [];
  for (const [key, { path, rows }] of Object.entries(groups)) {
    const limit = limitFor(key, schedules);
    const count = rows.length;
    if (count <= limit) continue;
    over[key] = { count, limit };
    const schedule = key.startsWith("schedule:") ? key.slice(9) : undefined;
    const s = schedules.find((x) => x.path === schedule);
    const never = NEVER_DISABLE.includes(path);
    // A repeat is one identical request. A run whose arguments were not read, or a stuck notice (the gate lets those
    // through), counts as its own request.
    const repeats = Math.max(...Object.values(rows.reduce((n: Record<string, number>, j, i) => {
      const a = j.args as Record<string, unknown> | null | undefined;
      const k = a && typeof a === "object" && !Array.isArray(a) && a.stuck !== true ? canon(a) : `?${i}`;
      n[k] = (n[k] ?? 0) + 1;
      return n;
    }, {})));
    const disable = !never && s?.enabled ? schedule : undefined;
    const gate = !never && !schedule && GATED.includes(path) && repeats > limit;
    // a stop is tried each check until done; a mail-only trip is made at most once an hour per key
    if (!disable && !gate && now - (last[key] ?? 0) < 3600e3) continue;
    const plan: Plan = { path, disable, gate, trip: { id: `${key}@${new Date(now).toISOString()}`,
      key, at: now, count, limit, status: "planned", stop: !!(disable || gate), mailed: false,
      action: never ? "mail only (never switched off)"
        : disable ? `disabled schedule ${schedule} (runs ${path})`
        : schedule ? `mail only: schedule ${schedule} is ${s ? "already off" : "gone"}`
        : gate ? `named ${path} in variable ${OFF}: its first step skips the work of later runs; Windmill still creates them`
        : `mail only: Windmill cannot stop runs that have no schedule${GATED.includes(path) ? `; not one request repeating (at most ${repeats} identical)` : ""}`,
      undo: disable ? `re-enable: Windmill > Schedules > ${schedule} > Enable`
        : gate ? `re-allow: delete the "${path}" key from variable ${OFF}` : "nothing to undo" } };
    plans.push(plan);
  }
  const trips = [...kept, ...plans.map((p) => p.trip)];
  return { next: { at: now, live, over, trips } as State, trips: plans, mail: mailFor(trips.filter((t) => t.mailed === false)) };
}

export function mailFor(trips: Trip[]) {
  if (!trips.length) return null;
  const name = (t: Trip) => (t.key.startsWith("schedule:") ? `schedule ${t.key.slice(9)}` : t.key);
  return {
    subject: `Run breaker: ${trips.map((t) => `${name(t)} ran ${t.count} times in an hour`).join("; ")}`.slice(0, 120),
    body: [...trips.flatMap((t) => [`${name(t)}: ${t.count} root runs in the hour before ${new Date(t.at).toISOString()}, limit ${t.limit}.`,
      `  ${t.status === "done" ? "Done" : t.status === "planned" ? "Dry run, would have" : `Not done (${t.status})`}: ${t.action}.`,
      `  To undo: ${t.undo}.`, ""]),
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
  // The list leaves out arguments; read them, for every run of a gated path, only when that path is over its limit
  // (none in a normal hour: on_merge peaked at 5 from Dec 3 to 7). Bounded by the 2,000-row list above.
  for (const path of GATED) {
    const rows = jobs.filter((j) => j.script_path === path && !j.schedule_path && j.id);
    if (rows.length > limitFor(path, [])) for (let i = 0; i < rows.length; i += 25) {
      await Promise.all(rows.slice(i, i + 25).map(async (j) => {
        try { j.args = (await call(`jobs_u/get/${j.id}`))?.args; } catch { /* unread: counts as its own request */ }
      }));
    }
  }
  const schedules: Schedule[] = await call("schedules/list?per_page=100");
  const state: State | null = await readVar(STATE);
  const result = decide(jobs, schedules, state ?? {}, now, live);
  if (!live) return { live, over: result.next.over, trips: result.trips.map((t) => t.trip), mail: result.mail };
  let exists = state !== null;
  let saveError = "";
  const save = async () => {
    try {
      await writeVar(STATE, result.next, exists, "f/ops/run_breaker: last check, paths over their limit, trips of the last 24 h and any not yet mailed");
      exists = true;
      return true;
    } catch (e) { saveError = (e as Error).message; return false; }
  };
  for (const t of result.trips) t.trip.status = t.trip.stop ? "not attempted" : "done";
  const failed: string[] = [];
  // Each stop is saved before it is tried and after, so a later failure cannot hide one already done.
  for (const t of result.trips) {
    if (!t.trip.stop) continue;
    t.trip.status = "started, result unknown: check it by hand";
    if (!(await save())) { // never act without a saved record; the next check tries again
      t.trip.status = "not attempted: the state could not be saved";
      break;
    }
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
  }
  await save(); // saved with mailed: false before the mail, so a failed mail is resent next check
  const pending = (result.next.trips ?? []).filter((t) => t.mailed === false);
  let message_id: string | null = null;
  if (pending.length) {
    const mail = mailFor(pending)!;
    if (saveError) mail.body += `\n\nThe run breaker could not save its state (${saveError}), so backlog_watch may show an older status: this mail is the record.`;
    const key = await call(`variables/get_value/${KEY}`);
    const r = await fetch(`https://api.agentmail.to/v0/inboxes/${encodeURIComponent(FROM)}/messages/send`, { method: "POST",
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify({ to: [TO], subject: mail.subject, text: mail.body, labels: ["run-breaker"] }) });
    if (!r.ok) throw new Error(`agentmail HTTP ${r.status}`); // saved unmailed: resent next check, shown by backlog_watch
    message_id = (await r.json().catch(() => null))?.message_id ?? "accepted, unreadable reply";
    for (const t of pending) t.mailed = true;
    await save(); // if this fails, the next check mails these again: chosen over losing one
  }
  if (failed.length || saveError)
    throw new Error(`run breaker: ${[...failed, ...(saveError ? [`state not saved: ${saveError}`] : [])].join("; ")}${message_id ? " (mailed)" : ""}`);
  return { live, over: result.next.over, trips: result.trips.map((t) => t.trip.id), message_id };
}
