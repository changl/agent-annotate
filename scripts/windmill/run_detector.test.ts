import { expect, test } from "bun:test";
import { detect } from "./run_detector";

const now = Date.parse("2026-12-03T14:00:00Z");
const time = (minutes: number) => new Date(now + minutes * 60e3).toISOString();
const path = "f/uat/on_merge";
const schedule = { path: "f/fld_ops/fixture_doctor_schedule", script_path: "f/host/step",
  schedule: "0 35 * * * *", enabled: true, edited_at: time(-90) };
const check = { now, listed: [schedule], current: [schedule] };
const runs = (n: number, start = -n) => Array.from({ length: n }, (_, i) => ({
  id: `merge-${start + i}`, created_at: time(start + i), parent_job: null, script_path: path,
  schedule_path: null, args: i % 2 ? { repos: [{ repo: "sample", commit: "private" }], stuck: false }
    : { stuck: false, repos: [{ commit: "private", repo: "sample" }] },
}));
const scheduled = (n: number) => runs(n).map((j) => ({
  ...j, id: "scheduled-" + j.id, script_path: schedule.script_path, schedule_path: schedule.path,
}));

test("one coordinator notice, no arguments or actions, silent on restart with restored state", () => {
  const jobs = runs(12);
  const first = detect({ ...check, pages: [jobs.slice(0, 8), jobs.slice(6)] }, {});
  expect(first).toEqual({
    next: { [path]: { openedAt: now } },
    notice: { to: "coordinator", text: "Suspected runaway. 12 root runs of f/uat/on_merge with the same request in the last hour (limit 8). Check the trigger. No changes made." },
  });
  const restart = Bun.spawnSync({
    cmd: [process.execPath, "--no-env-file", "--no-install", "-e", `
      import { detect } from "./run_detector";
      const [check, saved] = JSON.parse(await Bun.stdin.text());
      console.log(JSON.stringify(detect(check, saved)));
    `],
    cwd: import.meta.dir, env: {},
    stdin: Buffer.from(JSON.stringify([{ ...check, now: now + 15 * 60e3, pages: [jobs, runs(10, 1)] }, first.next])),
  });
  expect(restart.exitCode).toBe(0);
  expect(JSON.parse(restart.stdout.toString())).toEqual({ next: first.next, notice: null });
});

test("twenty copies of a 100-row page count one scheduled root, later distinct IDs still count", () => {
  const jobs = scheduled(7);
  const page = [jobs[0], ...runs(99).map((j) => ({ ...j, script_path: "f/other" }))];
  const repeated = Array(20).fill(page);
  expect(detect({ ...check, pages: repeated }, {}).notice).toBeNull();
  expect(detect({ ...check, pages: [...repeated, jobs.slice(0, 6)] }, {}).notice).toBeNull();
  const result = detect({ ...check, pages: [...repeated, jobs.slice(0, 6), jobs.slice(5)] }, {});
  expect(result.notice?.text).toContain("7 root runs of f/host/step from schedule f/fld_ops/fixture_doctor_schedule");
  expect(result.notice?.to).toBe("coordinator");
});

test("no evidence from child, unknown, stuck, unrelated, out-of-window or duplicate jobs", () => {
  const jobs = runs(8);
  const extra = [{ parent_job: "parent" }, { id: "" }, { args: null }, { args: undefined }, { args: {} },
    { args: { stuck: true } }, { created_at: time(-60) }, { created_at: time(1) }, { created_at: "invalid" },
    { schedule_path: "missing" }, { script_path: "f/other" }];
  const other = runs(12).map((j, i) => ({ ...j, id: `other-${i}`, args: { commit: i } }));
  const pages = [jobs, jobs, other, ...extra.map((patch, i) =>
    runs(12).map((j) => ({ ...j, id: `${i}-${j.id}`, ...patch })))];
  expect(detect({ ...check, pages }, {})).toEqual({ next: {}, notice: null });
});

test("recheck the schedule after listing and discard pre-edit roots even with a stable snapshot", () => {
  const pages = [scheduled(12)];
  const edits = [{ script_path: "f/fld_ops/down_alert" }, { enabled: false }, { edited_at: time(-7) },
    { schedule: "0 */5 * * * *" }];
  for (const edit of edits) {
    const current = [{ ...schedule, ...edit }];
    expect(detect({ ...check, pages, current }, {})).toEqual({ next: {}, notice: null });
    expect(detect({ ...check, pages, listed: current, current }, {}).notice).toBeNull();
  }
  expect(detect({ ...check, pages, current: [] }, {}).notice).toBeNull();
  // Both revisions alone qualify. A changed revision between snapshots invalidates this check.
  const current = [{ ...schedule, edited_at: time(-20) }];
  expect(detect({ ...check, pages, current }, {}).notice).toBeNull();
  expect(detect({ ...check, pages, listed: current, current }, {}).notice?.text).toContain("12 root runs");
});

test("two simultaneous suspects share one notice and a clear affects only its own source", () => {
  const pages = [runs(9), scheduled(7)];
  const first = detect({ ...check, pages }, {});
  expect(first.notice?.to).toBe("coordinator");
  expect(first.notice?.text).toContain("9 root runs");
  expect(first.notice?.text).toContain("7 root runs");
  const key = `schedule:${schedule.path}`;
  const cleared = detect({ ...check, pages, clears: { [key]: now } }, first.next);
  expect(cleared).toEqual({ next: { [path]: { openedAt: now }, [key]: { clearedAt: now } }, notice: null });
});

test("clear covers roots arriving while open, then only nine distinct post-clear copies reopen", () => {
  const first = detect({ ...check, pages: [runs(12)] }, {});
  const clearedAt = now + 10 * 60e3;
  const cleared = detect({ ...check, now: clearedAt, pages: [], clears: { [path]: clearedAt } }, first.next);
  expect(cleared).toEqual({ next: { [path]: { clearedAt } }, notice: null });
  const late = [runs(12), runs(10, 1)]; // includes one exactly at the clear
  const later = { ...check, now: now + 20 * 60e3 };
  const fresh = runs(9, 11);
  const eight = detect({ ...later, pages: [...late, fresh.slice(0, 8), fresh.slice(0, 8)] }, cleared.next);
  expect(eight).toEqual(cleared);
  const again = detect({ ...later, pages: [...late, fresh] }, eight.next);
  expect(again.notice?.text).toContain("9 root runs");
  expect(again.next).toEqual({ [path]: { openedAt: later.now } });
  expect(detect({ ...later, pages: [fresh], clears: { [path]: clearedAt } }, again.next).notice).toBeNull();
});
