// bun test scripts/windmill
import { expect, test } from "bun:test";
import { decide, limitFor, main, perHour } from "./run_breaker";
import { breakerProblems } from "./backlog_watch";

const now = Date.parse("2026-12-03T14:00:00Z");
const runs = (path: string, n: number, minutesApart = 5) =>
  Array.from({ length: n }, (_, i) => ({ script_path: path, created_at: new Date(now - i * minutesApart * 60e3).toISOString() }));
const schedules = [
  { path: "f/fld_ops/alert_watch", script_path: "f/fld_ops/alert_watch", schedule: "0 */5 * * * *", enabled: true },
  { path: "f/fld_ops/bead_scheduler_schedule", script_path: "f/fld_ops/bead_scheduler", schedule: "0 1/10 * * * *", enabled: true },
  { path: "f/sweep/board_checks", script_path: "f/sweep/board_checks", schedule: "0 5 * * * *", enabled: true },
  { path: "f/uat/nightly", script_path: "f/uat/suite", schedule: "0 17 3 * * *", enabled: false },
];

test("limits follow each schedule's rate", () => {
  expect([perHour("0 */5 * * * *"), perHour("0 1/10 * * * *"), perHour("2 9/10 * * * *"), perHour("0 * * * * *"),
    perHour("0 25 */2 * * *"), perHour("0 15,45 * * * *")]).toEqual([12, 6, 6, 60, 1, 2]);
  expect(limitFor("f/fld_ops/alert_watch", schedules)).toBe(36);
  expect(limitFor("f/fld_ops/bead_scheduler", schedules)).toBe(18);
  expect(limitFor("f/sweep/board_checks", schedules)).toBe(6);
  expect(limitFor("f/uat/suite", schedules)).toBe(8); // its only schedule is off
  expect(limitFor("f/uat/on_merge", schedules)).toBe(8);
});

test("normal traffic trips nothing", () => {
  const jobs = [...runs("f/fld_ops/alert_watch", 12), ...runs("f/fld_ops/bead_scheduler", 6), ...runs("f/uat/on_merge", 5, 1),
    ...runs("f/sweep/board_checks", 3, 30)];
  const r = decide(jobs, schedules, {}, now, true);
  expect(r.trips).toEqual([]);
  expect(r.mail).toBeNull();
});

test("the Dec 1 on_merge loop trips once, blocks via the variable, and is not counted again", () => {
  const loop = runs("f/uat/on_merge", 12); // every 5 min, as Nov 30 - Dec 1
  let r = decide(loop, schedules, {}, now, true);
  expect(r.trips.map((t) => [t.path, t.block, t.disable])).toEqual([["f/uat/on_merge", true, []]]);
  expect(r.mail?.subject).toBe("Run breaker: f/uat/on_merge ran 12 times in an hour");
  expect(r.mail?.body).toContain('re-allow: delete the "f/uat/on_merge" key from variable f/ops/run_breaker_off');
  r = decide(loop, schedules, r.next, now + 300e3, true); // the same runs again: no second trip or mail
  expect(r.mail).toBeNull();
  expect(r.next.tripped?.["f/uat/on_merge"]).toBeDefined();
  expect(decide([], schedules, r.next, now + 25 * 3600e3, true).next.tripped).toEqual({}); // expires after a day
});

test("a scheduled path loses its schedule; the watchers and dry run change nothing", () => {
  const jobs = [...runs("f/sweep/board_checks", 7, 8), ...runs("f/ops/backlog_watch", 30, 2)];
  const live = decide(jobs, [...schedules, { path: "f/ops/backlog_watch", script_path: "f/ops/backlog_watch",
    schedule: "0 */10 * * * *", enabled: true }], {}, now, true);
  const byPath = Object.fromEntries(live.trips.map((t) => [t.path, t]));
  expect(byPath["f/sweep/board_checks"].disable).toEqual(["f/sweep/board_checks"]);
  expect(byPath["f/sweep/board_checks"].trip.undo).toBe("re-enable: Windmill > Schedules > f/sweep/board_checks > Enable");
  expect(byPath["f/ops/backlog_watch"].disable).toEqual([]); // never switched off
  expect(byPath["f/ops/backlog_watch"].block).toBe(false);
  const dry = decide(jobs, schedules, {}, now, false);
  expect(dry.trips.every((t) => !t.disable.length && !t.block)).toBe(true);
  expect(dry.mail?.body).toContain("dry run, would have disabled schedule f/sweep/board_checks");
  expect(dry.next.over?.["f/sweep/board_checks"]).toEqual({ count: 7, limit: 6 });
});

// REDs from the D69 review (R/ready-guardrail-review-1, red239.test.ts and red239b.test.ts), inputs from live Windmill.
test("P1-A: one hourly board_checks run must not trip its 6/h limit when jobs/list ignores page", async () => {
  const at = new Date().toISOString();
  const rows = [{ id: "bc", script_path: "f/sweep/board_checks", created_at: at },
    ...Array.from({ length: 112 }, (_, i) => ({ id: "o" + i, script_path: "f/other/p" + i, created_at: at }))];
  const sched = [{ path: "f/sweep/board_checks", script_path: "f/sweep/board_checks", schedule: "0 5 * * * *", enabled: true }];
  process.env.WM_WORKSPACE = "chang";
  process.env.BASE_URL = "http://wm.invalid";
  process.env.WM_TOKEN = "x";
  const real = globalThis.fetch;
  globalThis.fetch = (async (url: string) => { // the same 113 rows for any page, as live Windmill 1.894.1 does
    const u = String(url);
    const body = u.includes("jobs/list") ? rows : u.includes("schedules/list") ? sched : null;
    return body === null ? new Response("not found", { status: 404 }) : new Response(JSON.stringify(body), { status: 200 });
  }) as any;
  try {
    const r: any = await main(false, true); // dry_run: returns the decision, writes nothing
    expect(r.next.over["f/sweep/board_checks"]).toBeUndefined(); // was { count: 20, limit: 6 }
  } finally { globalThis.fetch = real; }
});

const late = Date.parse("2026-12-03T22:50:00Z");
const lateAt = (min: number) => new Date(late - min * 60e3).toISOString();

test("P1-B: webhook host work must not switch off the hourly cleanup and fixture schedules", () => {
  const hostSchedules = [
    { path: "f/fld_ops/fixture_doctor_schedule", script_path: "f/host/step", schedule: "0 35 * * * *", enabled: true },
    { path: "f/fld_ops/cleanup_hourly_schedule", script_path: "f/host/step", schedule: "0 15 * * * *", enabled: true },
  ];
  // 22:00-22:50Z: 11 webhook roots (agents' host work) + the 2 hourly schedules = 13 > the old limit 12
  const jobs = [...Array.from({ length: 11 }, (_, i) => ({ script_path: "f/host/step", created_at: lateAt(1 + 4 * i) })),
    { script_path: "f/host/step", schedule_path: "f/fld_ops/cleanup_hourly_schedule", created_at: lateAt(15) },
    { script_path: "f/host/step", schedule_path: "f/fld_ops/fixture_doctor_schedule", created_at: lateAt(35) }];
  const r = decide(jobs, hostSchedules, {}, late, true);
  const t = r.trips.find((x) => x.path === "f/host/step");
  expect(t?.disable ?? []).toEqual([]); // was both schedules, while the webhook runs carry on
});

test("P1-C: a live block stays visible until it is undone", () => {
  const loop = Array.from({ length: 12 }, (_, i) => ({ script_path: "f/uat/on_merge", created_at: lateAt(5 * i) }));
  const first = decide(loop, [], {}, late, true);
  expect(first.trips[0].block).toBe(true); // f/uat/on_merge goes into f/ops/run_breaker_off
  const dayLater = decide([], [], first.next, late + 25 * 3600e3, true);
  // was: the trip expires after 24 h, so backlog_watch shows nothing while on_merge stays blocked
  expect(Object.keys(breakerProblems(JSON.stringify(dayLater.next)))).toContain("breaker:f/uat/on_merge");
});
