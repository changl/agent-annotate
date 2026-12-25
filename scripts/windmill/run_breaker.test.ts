// bun test scripts/windmill
import { expect, test } from "bun:test";
import { decide, limitFor, main, perHour } from "./run_breaker";

const now = Date.parse("2026-12-03T14:00:00Z");
const runs = (path: string, n: number, minutesApart = 5, schedule_path: string | null = null, args?: unknown) =>
  Array.from({ length: n }, (_, i) => ({ id: `${path}-${schedule_path}-${i}`, script_path: path, schedule_path,
    created_at: new Date(now - i * minutesApart * 60e3).toISOString(), ...(args === undefined ? {} : { args }) }));
const schedules = [
  { path: "f/fld_ops/alert_watch", script_path: "f/fld_ops/alert_watch", schedule: "0 */5 * * * *", enabled: true },
  { path: "f/fld_ops/bead_scheduler_schedule", script_path: "f/fld_ops/bead_scheduler", schedule: "0 1/10 * * * *", enabled: true },
  { path: "f/sweep/board_checks", script_path: "f/sweep/board_checks", schedule: "0 5 * * * *", enabled: true },
  { path: "f/uat/nightly", script_path: "f/uat/suite", schedule: "0 17 3 * * *", enabled: false },
  { path: "f/fld_ops/fixture_doctor_schedule", script_path: "f/host/step", schedule: "0 35 * * * *", enabled: true },
  { path: "f/fld_ops/cleanup_hourly_schedule", script_path: "f/host/step", schedule: "0 15 * * * *", enabled: true },
];
const merge = { repos: [{ repo: "product", before: "a", commit: "b" }] };
const distinct = (path: string, n: number) => runs(path, n, 5, null).map((j, i) => ({ ...j, args: { repos: [{ repo: "product", commit: `c${i}` }] } }));

test("limits follow each schedule's own rate", () => {
  expect([perHour("0 */5 * * * *"), perHour("0 1/10 * * * *"), perHour("2 9/10 * * * *"), perHour("0 * * * * *"),
    perHour("0 25 */2 * * *"), perHour("0 15,45 * * * *")]).toEqual([12, 6, 6, 60, 1, 2]);
  expect(limitFor("schedule:f/fld_ops/alert_watch", schedules)).toBe(36);
  expect(limitFor("schedule:f/fld_ops/bead_scheduler_schedule", schedules)).toBe(18);
  expect(limitFor("schedule:f/sweep/board_checks", schedules)).toBe(6);
  expect(limitFor("schedule:f/gone", schedules)).toBe(8);
  expect(limitFor("f/uat/on_merge", schedules)).toBe(8);
  expect(limitFor("f/host/step", schedules)).toBe(12);
  expect(limitFor("f/test/run", schedules)).toBe(8);
});

test("normal traffic trips nothing", () => {
  const jobs = [...runs("f/fld_ops/alert_watch", 12, 5, "f/fld_ops/alert_watch"),
    ...runs("f/fld_ops/bead_scheduler", 6, 10, "f/fld_ops/bead_scheduler_schedule"), ...runs("f/uat/on_merge", 5, 1, null, merge),
    ...runs("f/sweep/board_checks", 3, 30, "f/sweep/board_checks")];
  const r = decide(jobs, schedules, {}, now, true);
  expect(r.trips).toEqual([]);
  expect(r.mail).toBeNull();
});

test("the Dec 1 on_merge loop (one request repeated) gates on_merge once and is not counted again", () => {
  const loop = runs("f/uat/on_merge", 12, 5, null, merge); // every 5 min, as Nov 30 - Dec 1
  let r = decide(loop, schedules, {}, now, true);
  expect(r.trips.map((t) => [t.path, t.gate, t.disable])).toEqual([["f/uat/on_merge", true, undefined]]);
  expect(r.mail?.subject).toBe("Run breaker: f/uat/on_merge ran 12 times in an hour");
  expect(r.mail?.body).toContain("its first step skips the work of later runs; Windmill still creates them");
  expect(r.mail?.body).toContain('re-allow: delete the "f/uat/on_merge" key from variable f/ops/run_breaker_off');
  Object.assign(r.next.trips![0], { status: "done", mailed: true }); // as main leaves it
  r = decide(loop, schedules, r.next, now + 300e3, true); // the same runs again: no second trip or mail
  expect(r.mail).toBeNull();
  expect(r.next.trips).toHaveLength(1);
  expect(decide([], schedules, r.next, now + 25 * 3600e3, true).next.trips).toEqual([]); // expires after a day
});

// Review blocker 1: webhook runs of a shared flow must not switch off its healthy schedules.
test("a webhook burst on f/host/step leaves both hourly schedules on and is mailed only", () => {
  const jobs = [...runs("f/host/step", 1, 5, "f/fld_ops/fixture_doctor_schedule"), ...runs("f/host/step", 1, 5, "f/fld_ops/cleanup_hourly_schedule"),
    ...runs("f/host/step", 13, 4, null)];
  const r = decide(jobs, schedules, {}, now, true);
  expect(r.trips.map((t) => [t.trip.key, t.disable, t.gate])).toEqual([["f/host/step", undefined, false]]);
  expect(r.trips[0].trip.action).toBe("mail only: Windmill cannot stop runs that have no schedule");
  expect(decide(jobs.slice(0, 13), schedules, {}, now, true).trips).toEqual([]); // 2 scheduled + 11 webhook: under 12
});

test("nine independent merges on on_merge are mailed, not gated", () => {
  const r = decide(distinct("f/uat/on_merge", 9), schedules, {}, now, true);
  expect(r.trips.map((t) => [t.path, t.gate, t.disable])).toEqual([["f/uat/on_merge", false, undefined]]);
  expect(r.trips[0].trip.action).toContain("not one request repeating (at most 1 identical)");
  expect(r.trips[0].trip.undo).toBe("nothing to undo");
});

test("a schedule over its own rate loses that schedule only; the watchers are mail only", () => {
  const jobs = [...runs("f/host/step", 7, 8, "f/fld_ops/fixture_doctor_schedule"), ...runs("f/host/step", 1, 8, "f/fld_ops/cleanup_hourly_schedule"),
    ...runs("f/ops/backlog_watch", 30, 2, "f/ops/backlog_watch")];
  const r = decide(jobs, [...schedules, { path: "f/ops/backlog_watch", script_path: "f/ops/backlog_watch",
    schedule: "0 */10 * * * *", enabled: true }], {}, now, true);
  const byKey = Object.fromEntries(r.trips.map((t) => [t.trip.key, t]));
  expect(Object.keys(byKey).sort()).toEqual(["schedule:f/fld_ops/fixture_doctor_schedule", "schedule:f/ops/backlog_watch"]);
  expect(byKey["schedule:f/fld_ops/fixture_doctor_schedule"].disable).toBe("f/fld_ops/fixture_doctor_schedule");
  expect(byKey["schedule:f/fld_ops/fixture_doctor_schedule"].trip.undo).toBe("re-enable: Windmill > Schedules > f/fld_ops/fixture_doctor_schedule > Enable");
  expect(byKey["schedule:f/ops/backlog_watch"].disable).toBeUndefined(); // never switched off
});

// Review blocker 2: an unscheduled path with no gate is reported as mail only, never as blocked.
test("a burst on an ungated unscheduled path writes no variable", () => {
  const r = decide(runs("f/test/run", 9, 5, null, merge), schedules, {}, now, true);
  expect(r.trips.map((t) => [t.path, t.gate, t.disable])).toEqual([["f/test/run", false, undefined]]);
  expect(r.mail?.body).not.toContain("run_breaker_off");
});

// Review blocker 3: a dry state never holds back a live trip.
test("an older dry-run state does not suppress a live trip", () => {
  const loop = runs("f/uat/on_merge", 12, 5, null, merge);
  const dry = decide(loop, schedules, {}, now, false);
  expect(dry.trips).toHaveLength(1);
  const old = { at: now, live: false, tripped: { "f/uat/on_merge": { at: now } }, trips: dry.next.trips } as any;
  expect(decide(loop, schedules, old, now + 300e3, true).trips.map((t) => t.gate)).toEqual([true]);
});

// Review 2 blocker 1: only an enabled schedule's runs under its current target and settings can switch it off.
test("a repointed, slowed or already-off schedule is not switched off by its older runs", () => {
  const old = runs("f/host/step", 12, 4, "f/fld_ops/fixture_doctor_schedule"); // hourly schedule: limit 6
  const set = (s: object) => schedules.map((x) => (x.path === "f/fld_ops/fixture_doctor_schedule" ? { ...x, ...s } : x));
  expect(decide(old, set({}), {}, now, true).trips.map((t) => t.disable)).toEqual(["f/fld_ops/fixture_doctor_schedule"]);
  expect(decide(old, set({ script_path: "f/fld_ops/down_alert" }), {}, now, true).trips).toEqual([]); // repointed
  expect(decide(old, set({ edited_at: new Date(now - 10 * 60e3).toISOString() }), {}, now, true).trips).toEqual([]); // 3 runs since the edit
  expect(decide(old, set({ enabled: false }), {}, now, true).trips.map((t) => [t.disable, t.trip.action, t.trip.undo]))
    .toEqual([[undefined, "mail only: schedule f/fld_ops/fixture_doctor_schedule is already off", "nothing to undo"]]);
});

// Review 2 blockers 2 and 3: key order does not split one request; stuck notices are not evidence for the gate.
test("one request in two key orders gates; nine identical stuck notices do not", () => {
  const a = { repos: [{ repo: "product", commit: "same" }], stuck: false };
  const b = { stuck: false, repos: [{ commit: "same", repo: "product" }] };
  const twelve = runs("f/uat/on_merge", 12, 5, null).map((j, i) => ({ ...j, args: i % 2 ? a : b }));
  expect(decide(twelve, schedules, {}, now, true).trips.map((t) => t.gate)).toEqual([true]);
  const notices = decide(runs("f/uat/on_merge", 9, 5, null, { stuck: true, notice: { repo: "product", commit: "b" } }), schedules, {}, now, true);
  expect(notices.trips.map((t) => [t.gate, t.trip.action])).toEqual([[false,
    "mail only: Windmill cannot stop runs that have no schedule; not one request repeating (at most 1 identical)"]]);
});

// Review 2 blocker 4: a failed or mail-only trip never holds back a later stop; mail-only trips still mail once an hour.
test("a failed gate is tried again and a mail-only trip does not hide the ninth copy", () => {
  const loop = runs("f/uat/on_merge", 12, 5, null, merge);
  const first = decide(loop, schedules, {}, now, true);
  Object.assign(first.next.trips![0], { status: "failed: HTTP 503", mailed: true });
  const later = now + 300e3;
  const again = [{ ...loop[0], id: "new", created_at: new Date(later - 60e3).toISOString() }, ...loop];
  expect(decide(again, schedules, first.next, later, true).trips.map((t) => t.gate)).toEqual([true]);
  const eight = [...loop.slice(0, 8), { ...loop[8], args: { repos: [{ repo: "product", commit: "other" }] } }];
  const alert = decide(eight, schedules, {}, now, true);
  expect(alert.trips.map((t) => t.gate)).toEqual([false]);
  Object.assign(alert.next.trips![0], { status: "done", mailed: true });
  expect(decide(eight, schedules, alert.next, later, true).trips).toEqual([]); // nothing new: no second mail
  const ninth = [{ ...loop[0], id: "ninth", created_at: new Date(later - 60e3).toISOString() }, ...eight];
  expect(decide(ninth, schedules, alert.next, later, true).trips.map((t) => t.gate)).toEqual([true]);
});

type Call = { method: string; path: string; body?: any };
type Fault = string | null | ((path: string, body: any) => Response | undefined);
async function withFetch(jobs: unknown[], fault: Fault, fn: (calls: Call[]) => Promise<void>, details: (id: string) => unknown = () => ({ args: merge })) {
  const before = globalThis.fetch;
  const calls: Call[] = [];
  process.env.WM_WORKSPACE = "w";
  process.env.BASE_URL = "http://wm.test";
  globalThis.fetch = (async (url: string, req: RequestInit = {}) => {
    const path = new URL(url).pathname.replace(/^\/api\/w\/w\//, "");
    const body = req.body ? JSON.parse(req.body as string) : undefined;
    calls.push({ method: req.method ?? "GET", path, body });
    if (path === fault) return new Response("", { status: 403 });
    const faulted = typeof fault === "function" ? fault(path, body) : undefined;
    if (faulted) return faulted;
    if (path === "jobs/list") return Response.json(jobs);
    if (path.startsWith("jobs_u/get/")) return Response.json(details(path.slice(11)));
    if (path === "schedules/list") return Response.json(schedules);
    if (path.startsWith("variables/get_value/f/ops/run_breaker")) return new Response("", { status: 404 });
    if (path === "variables/get_value/f/ops/agentmail_changbot") return Response.json("k");
    if (path.endsWith("/messages/send")) return Response.json({ message_id: "m1" });
    return Response.json({});
  }) as typeof fetch;
  try { await fn(calls); } finally { globalThis.fetch = before; }
}
const fresh = (path: string, n: number, schedule_path: string | null) =>
  Array.from({ length: n }, (_, i) => ({ id: `${schedule_path}-${i}`, script_path: path, schedule_path,
    created_at: new Date(Date.now() - (i + 1) * 60e3).toISOString() }));

// Review blocker 3: live=false only reads.
test("live=false reads only: no state, variable, schedule or mail write", async () => {
  await withFetch([...fresh("f/uat/on_merge", 12, null), ...fresh("f/host/step", 7, "f/fld_ops/cleanup_hourly_schedule")], null, async (calls) => {
    const r: any = await main(false);
    expect(calls.filter((c) => c.method !== "GET").map((c) => c.path)).toEqual([]);
    expect(r.trips.map((t: any) => t.key).sort()).toEqual(["f/uat/on_merge", "schedule:f/fld_ops/cleanup_hourly_schedule"]);
  });
});

// Review blocker 4: a failed second disable keeps the first one's record, undo and mail.
test("a 403 on the second disable keeps the first disable saved and mailed", async () => {
  const jobs = [...fresh("f/host/step", 7, "f/fld_ops/fixture_doctor_schedule"), ...fresh("f/host/step", 7, "f/fld_ops/cleanup_hourly_schedule")];
  await withFetch(jobs, "schedules/setenabled/f/fld_ops/cleanup_hourly_schedule", async (calls) => {
    await expect(main(true)).rejects.toThrow("HTTP 403");
    const writes = calls.filter((c) => c.path === "variables/create" || c.path.startsWith("variables/update/f/ops/run_breaker_state"));
    const saved = JSON.parse(writes.at(-1)!.body.value);
    const status = Object.fromEntries(saved.trips.map((t: any) => [t.key, t.status]));
    expect(status["schedule:f/fld_ops/fixture_doctor_schedule"]).toBe("done");
    expect(status["schedule:f/fld_ops/cleanup_hourly_schedule"]).toContain("failed: schedules/setenabled/f/fld_ops/cleanup_hourly_schedule: HTTP 403");
    const firstDisable = calls.findIndex((c) => c.path === "schedules/setenabled/f/fld_ops/fixture_doctor_schedule");
    expect(calls.slice(0, firstDisable).some((c) => c.path === "variables/create")).toBe(true); // saved before acting
    const mail = calls.find((c) => c.path.endsWith("/messages/send"))!.body.text;
    expect(mail).toContain("re-enable: Windmill > Schedules > f/fld_ops/fixture_doctor_schedule > Enable");
    expect(mail).toContain("Not done (failed: schedules/setenabled/f/fld_ops/cleanup_hourly_schedule: HTTP 403)");
  });
});

// Review 2 blocker 2: a readable reply with no arguments is not one repeated request.
test("nine runs whose details have absent or null arguments are mailed, not gated", async () => {
  await withFetch(fresh("f/uat/on_merge", 9, null), null, async () => {
    const r: any = await main(false);
    expect(r.trips.map((t: any) => t.action)).toEqual(["mail only: Windmill cannot stop runs that have no schedule; not one request repeating (at most 1 identical)"]);
  }, (id) => (id.endsWith("0") ? { args: null } : {}));
});

// Review 2 blocker 5: a repeat older than 50 newer distinct requests is still read and gated.
test("50 newer distinct merges do not hide 12 copies of one request", async () => {
  const jobs = fresh("f/uat/on_merge", 62, null).map((j, i) => ({ ...j, id: i < 50 ? `d${i}` : `loop${i}`,
    created_at: new Date(Date.now() - (i + 1) * 50e3).toISOString() }));
  await withFetch(jobs, null, async (calls) => {
    const r: any = await main(false);
    expect(calls.filter((c) => c.path.startsWith("jobs_u/get/"))).toHaveLength(62);
    expect(r.trips.map((t: any) => [t.count, t.action.startsWith("named f/uat/on_merge")])).toEqual([[62, true]]);
  }, (id) => ({ args: id.startsWith("loop") ? merge : { repos: [{ repo: "product", commit: id }] } }));
});

// Review 2 blocker 6: a state save that fails after the first stop still mails at once, never tries the next stop
// unsaved, and keeps "not attempted" apart from "result unknown".
test("a 503 on the result save mails at once and leaves the second stop not attempted", async () => {
  const jobs = [...fresh("f/host/step", 7, "f/fld_ops/fixture_doctor_schedule"), ...fresh("f/host/step", 7, "f/fld_ops/cleanup_hourly_schedule")];
  await withFetch(jobs, (path) => (path.startsWith("variables/update/f/ops/run_breaker_state") ? new Response("", { status: 503 }) : undefined), async (calls) => {
    await expect(main(true)).rejects.toThrow("state not saved: variables/update/f/ops/run_breaker_state: HTTP 503");
    expect(calls.filter((c) => c.path.startsWith("schedules/setenabled/")).map((c) => c.path)).toEqual(["schedules/setenabled/f/fld_ops/fixture_doctor_schedule"]);
    const saved = JSON.parse(calls.find((c) => c.path === "variables/create")!.body.value);
    expect(saved.trips.map((t: any) => t.status)).toEqual(["started, result unknown: check it by hand", "not attempted"]);
    const mail = calls.filter((c) => c.path.endsWith("/messages/send")).map((c) => c.body.text);
    expect(mail).toHaveLength(1);
    expect(mail[0]).toContain("Done: disabled schedule f/fld_ops/fixture_doctor_schedule");
    expect(mail[0]).toContain("Not done (not attempted: the state could not be saved)");
    expect(mail[0]).toContain("could not save its state");
  });
});

test("a trip whose mail failed is kept past 24 h and resent until a mail goes through", async () => {
  let saved: any;
  await withFetch(fresh("f/host/step", 7, "f/fld_ops/fixture_doctor_schedule"), (path, body) => {
    if (path === "variables/create" || path.startsWith("variables/update/f/ops/run_breaker_state")) saved = JSON.parse(body.value);
    if (path.endsWith("/messages/send")) return new Response("", { status: 503 });
  }, async () => {
    await expect(main(true)).rejects.toThrow("agentmail HTTP 503");
  });
  expect(saved.trips.map((t: any) => [t.status, t.mailed])).toEqual([["done", false]]);
  const later = decide([], schedules, saved, saved.at + 25 * 3600e3, true);
  expect(later.next.trips).toHaveLength(1);
  expect(later.mail?.body).toContain("re-enable: Windmill > Schedules > f/fld_ops/fixture_doctor_schedule > Enable");
  later.next.trips![0].mailed = true;
  expect(decide([], schedules, later.next, saved.at + 25 * 3600e3, true).next.trips).toEqual([]); // mailed: now it expires
});
