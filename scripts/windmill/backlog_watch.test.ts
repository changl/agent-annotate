// bun test scripts/windmill
import { expect, test } from "bun:test";
import { decide, failureMail, hostProblems, newFailures, problems } from "./backlog_watch";

const now = Date.parse("2026-11-26T07:30:00Z");
const ago = (min: number) => new Date(now - min * 60000).toISOString();

test("names waiting work, long runs and failing schedules", () => {
  // The queue as seen 2026-11-26 07:24Z: Rebex image steps and the per-minute down alert waiting behind them.
  const queue = [
    { id: "a", script_path: "f/rebex_image/host_step", running: false, scheduled_for: ago(6) },
    { id: "b", script_path: "f/rebex_image/host_step", running: false, scheduled_for: ago(18) },
    { id: "c", script_path: "f/fld_ops/down_alert", running: false, scheduled_for: ago(7) },
    { id: "d", script_path: "f/fld_ops/cleanup_hourly", running: false, scheduled_for: ago(-45) }, // next hour: fine
    { id: "e", script_path: "f/ops/job_failed_notice", running: false, scheduled_for: ago(4) }, // under 5 min: fine
    { id: "f", script_path: "f/fld_ops/cleanup_hourly", running: true, scheduled_for: ago(80), started_at: ago(70) },
    { id: "g", script_path: "f/rebex_image/host_step", running: true, scheduled_for: ago(20), started_at: ago(15) },
  ];
  const runs = {
    "f/fld_ops/cleanup_hourly_schedule": [{ success: false }, { success: false, canceled: true }, { success: false }, { success: false }],
    "f/sweep/board_checks": [{ success: true }, { success: false }, { success: false }],
    "f/usage/daily_report": [{ success: false }, { success: false }], // too few runs to call it a streak
  };
  expect(problems(queue, runs, now)).toEqual({
    "wait:f/rebex_image/host_step": "f/rebex_image/host_step: 2 waiting for a worker, the oldest 18 min",
    "wait:f/fld_ops/down_alert": "f/fld_ops/down_alert: 1 waiting for a worker, the oldest 7 min",
    "long:f": "f/fld_ops/cleanup_hourly has been running 70 min",
    "fail:f/fld_ops/cleanup_hourly_schedule": "f/fld_ops/cleanup_hourly_schedule: its last 3 runs failed",
  });
  expect(problems([], {}, now)).toEqual({});
});

test("mails once a problem lasts two checks, again only for something new, a reminder, and once when clear", () => {
  const one = { "wait:f/a": "f/a: 3 waiting for a worker, the oldest 9 min" };
  let r = decide({}, one, now);
  expect(r.mail).toBeNull(); // a single check is not yet a backlog
  r = decide(r.next, one, now + 300e3);
  expect(r.mail?.subject).toBe("Work is piling up: 1 new or changed problem");
  expect(r.mail?.body).toContain("- f/a: 3 waiting for a worker, the oldest 9 min (new)");
  r = decide(r.next, one, now + 600e3);
  expect(r.mail).toBeNull(); // unchanged: no repeat
  const two = { ...one, "wait:f/x": "f/x: 1 waiting for a worker, the oldest 6 min" };
  r = decide(r.next, two, now + 900e3);
  expect(r.mail).toBeNull(); // the new one has lasted only one check
  r = decide(r.next, two, now + 1200e3);
  expect(r.mail?.subject).toBe("Work is piling up: 1 new or changed problem");
  expect(r.mail?.body).toContain("- f/x: 1 waiting for a worker, the oldest 6 min (new)");
  expect(r.mail?.body).not.toContain("9 min"); // changed items only
  r = decide(r.next, two, now + 1200e3 + 6 * 3600e3);
  expect(r.mail?.subject).toBe("Work is piling up: 2 problems still open"); // 6 h reminder
  r = decide(r.next, {}, now + 7 * 3600e3);
  expect(r.mail?.subject).toBe("Queues and Macs are clear again");
  r = decide(r.next, {}, now + 7 * 3600e3 + 300e3);
  expect(r.mail).toBeNull();
});

test("no all-clear while a new problem is still being confirmed", () => {
  const a = { "wait:f/a": "f/a: 1 waiting for a worker, the oldest 9 min" };
  const b = { "wait:f/b": "f/b: 1 waiting for a worker, the oldest 6 min" };
  let r = decide(decide({}, a, now).next, a, now + 300e3);
  expect(r.mail?.subject).toBe("Work is piling up: 1 new or changed problem");
  r = decide(r.next, b, now + 600e3); // a cleared as b appeared
  expect(r.mail).toBeNull();
  r = decide(r.next, b, now + 900e3);
  expect(r.mail?.body).toContain("f/b: 1 waiting for a worker, the oldest 6 min (new)");
  r = decide(decide(r.next, {}, now + 1200e3).next, a, now + 1500e3);
  expect(r.mail).toBeNull();
  r = decide(decide(r.next, a, now + 1800e3).next, {}, now + 2100e3); // a returns, is mailed, then clears
  expect(r.mail?.subject).toBe("Queues and Macs are clear again");
});

// agent-annotate-90ij / FLD-yc3zl: host_backlog.py keys each unread Orca message on its own, so every new message
// to an already-mailed coordinator mailed Chang again (13 -> 26 mails a day, 2026-12-15).
// Each check goes through JSON, as the state variable does between scheduled runs.
const step = (state: object, current: Record<string, string>, t: number) => decide(JSON.parse(JSON.stringify(state)), current, t);
const A = "FLD new work on the M1 (successor to o1a)", B = "Rebex on the M5Max";
const RUN_IDS: Record<string, string> = { [A]: "run_a1", [B]: "run_b2" };
// as host_backlog.py writes it: the shortened title, then the Run id; runId null = the installed host check (no id)
const utext = (run: string, min: number, runId: string | null = RUN_IDS[run]) =>
  `Orca mail to the coordinator of "${run}" unread for ${min} min${runId ? ` (Run ${runId})` : ""}`;
const unread = (id: string, run: string, min: number, runId?: string | null) => ({ [`unread:${id}`]: utext(run, min, runId) });
const min = (m: number) => now + m * 60e3;

test("groups unread mail by run, mails only new or changed problems, and no 6 h reminder for unread mail", () => {
  let r = step({}, { ...unread("m1", A, 30), ...unread("m2", A, 31) }, min(0));
  expect(r.mail).toBeNull();
  r = step(r.next, { ...unread("m1", A, 40), ...unread("m2", A, 41) }, min(10));
  expect(r.mail?.subject).toBe("Work is piling up: 1 new or changed problem");
  // per-item evidence: each message of the run is its own line
  expect(r.mail?.body).toContain(`- ${utext(A, 40)} (new)`);
  expect(r.mail?.body).toContain(`  - ${utext(A, 41)}`);
  // more unread mail to the same coordinator is the same incident: no mail, also once it has lasted
  r = step(r.next, { ...unread("m2", A, 51), ...unread("m3", A, 30) }, min(20));
  expect(r.mail).toBeNull();
  r = step(r.next, { ...unread("m2", A, 61), ...unread("m3", A, 40) }, min(30));
  expect(r.mail).toBeNull();
  // another run's coordinator is a new incident: one mail naming only that run
  r = step(r.next, { ...unread("m3", A, 50), ...unread("m4", B, 30) }, min(40));
  expect(r.mail).toBeNull();
  r = step(r.next, { ...unread("m3", A, 60), ...unread("m4", B, 40) }, min(50));
  expect(r.mail?.body).toContain(`- ${utext(B, 40)} (new)`);
  expect(r.mail?.body).not.toContain(A);
  expect(r.mail?.body).toContain("Also still open and mailed before: 1 problem.");
  // unchanged unread mail gets no reminder, however long it lasts
  r = step(r.next, { ...unread("m3", A, 70), ...unread("m4", B, 50) }, min(60 + 7 * 60));
  expect(r.mail).toBeNull();
  r = step(r.next, {}, min(70 + 7 * 60));
  expect(r.mail?.subject).toBe("Queues and Macs are clear again");
});

test("still mails each new incident kind at once while unread mail is open", () => {
  const kinds: Record<string, string> = {
    "wait:f/host/step": "f/host/step: 2 waiting for a worker, the oldest 9 min", // new unclaimed work
    "fail:f/sweep/board_checks": "f/sweep/board_checks: its last 3 runs failed", // urgent failure
    "long:j1": "f/host/step has been running 70 min",
    "missing:f/ops/offmac_backup_daily": "Schedule f/ops/offmac_backup_daily is gone, so its failures are no longer mailed (f/ops/backlog_watch OURS)", // lost ownership
    "orca:unreadable": "The host check could not read Orca: TimeoutError", // unreadable input
    "macs:unreadable": "The host check could not sample the Macs: mac-admit exited 1",
    "question:q1": `A worker in "${A}" has waited 61 min for an answer (its coordinator was reminded at 30 min)`,
    "worker:ctx_1": `An Orca worker in "${A}" is stuck: input for 61 min (its coordinator was reminded at 30 min)`,
    "busy:M5Max": "The M5Max has been over its limits (80% CPU or memory, load 2.5 per core) for 31 min (now CPU 95% busy, memory 60% used)",
  };
  const open = { ...unread("m1", A, 40) };
  const base = step(step({}, open, min(0)).next, open, min(10)).next;
  for (const [key, text] of Object.entries(kinds)) {
    let r = step(base, { ...open, [key]: text }, min(20));
    expect(r.mail).toBeNull(); // lasted one check only
    r = step(r.next, { ...open, [key]: text }, min(30));
    expect(r.mail?.body).toContain(`- ${text} (new)`);
    expect(r.mail?.body).not.toContain("unread for");
  }
});

test("a changed risk mails once; a lower or repeated risk does not", () => {
  const worker = (why: string, m: number) => ({ "worker:ctx_1": `An Orca worker in "${A}" is stuck: ${why} for ${m} min (its coordinator was reminded at 30 min)` });
  let r = step(step({}, worker("input", 60), min(0)).next, worker("input", 70), min(10));
  expect(r.mail?.body).toContain("is stuck: input for 70 min");
  r = step(r.next, worker("input", 80), min(20));
  expect(r.mail).toBeNull(); // only its minutes changed
  r = step(r.next, worker("unverifiable", 90), min(30));
  expect(r.mail?.body).toContain(`- An Orca worker in "${A}" is stuck: unverifiable for 90 min (its coordinator was reminded at 30 min) (changed)`);
  r = step(r.next, worker("input", 100), min(40));
  expect(r.mail).toBeNull(); // back to a risk already mailed in this episode
});

test("a problem that clears and comes back is mailed again", () => {
  const busy = { "busy:M5Max": "The M5Max has been over its limits (80% CPU or memory, load 2.5 per core) for 31 min (now CPU 95% busy)" };
  const other = { "wait:f/a": "f/a: 1 waiting for a worker, the oldest 9 min" };
  let r = step(step({}, busy, min(0)).next, busy, min(10));
  expect(r.mail?.body).toContain("(new)");
  r = step(r.next, other, min(20)); // the busy Mac cleared, other work still waiting
  expect(r.mail).toBeNull();
  r = step(r.next, { ...other, ...busy }, min(30));
  expect(r.mail?.body).toContain(`- ${other["wait:f/a"]} (new)`); // the waiting work has lasted two checks
  r = step(r.next, { ...other, ...busy }, min(40));
  expect(r.mail?.body).toContain(`- ${busy["busy:M5Max"]} (new)`);
  expect(r.mail?.body).not.toContain("f/a:");
});

test("an unreadable host feed holds open incidents instead of clearing and re-mailing them", () => {
  const quiet = { "host:quiet": "The M1Max host check (page Sends, Orca mail) has not reported for 40 min" };
  const orca = { "orca:unreadable": "The host check could not read Orca: TimeoutError" };
  let r = step(step({}, unread("m1", A, 40), min(0)).next, unread("m1", A, 50), min(10));
  expect(r.mail).not.toBeNull();
  r = step(step(r.next, quiet, min(20)).next, quiet, min(30));
  expect(r.mail?.body).toContain(`- ${quiet["host:quiet"]} (new)`); // the unreadable input itself is mailed
  expect(r.mail?.body).not.toContain("unread for");
  r = step(r.next, unread("m1", A, 80), min(40)); // the host check is back, the same mail still unread
  r = step(r.next, unread("m1", A, 90), min(50));
  expect(r.mail).toBeNull();
  r = step(step(r.next, orca, min(60)).next, orca, min(70)); // Orca unreadable: only that is new
  expect(r.mail?.body).toContain(`- ${orca["orca:unreadable"]} (new)`);
  r = step(step(r.next, unread("m1", A, 120), min(80)).next, unread("m1", A, 130), min(90));
  expect(r.mail).toBeNull();
});

test("an old state from before the change: what it mailed is not mailed again, and it still clears", () => {
  const old = { seen: { "unread:m1": 5, "unread:m2": 3 }, mailed: ["unread:m1", "unread:m2"], mail_at: min(-60) };
  let r = step(old, { ...unread("m1", A, 80), ...unread("m2", A, 60), ...unread("m3", A, 30) }, min(0));
  expect(r.mail).toBeNull();
  r = step(r.next, { ...unread("m2", A, 70), ...unread("m3", A, 40) }, min(10));
  expect(r.mail).toBeNull(); // m3 has lasted, but its run was mailed already
  expect(step(old, {}, min(0)).mail?.subject).toBe("Queues and Macs are clear again");
  // a saved state that was lost (a new variable) mails what is open once, after two checks, then stays quiet
  r = step({}, unread("m3", A, 50), min(20));
  expect(r.mail).toBeNull();
  r = step(r.next, unread("m3", A, 60), min(30));
  expect(r.mail?.subject).toBe("Work is piling up: 1 new or changed problem");
  expect(step(r.next, unread("m3", A, 70), min(40)).mail).toBeNull();
});

// Review of f64457b (Agent Annotate owner, 2026-12-16): grouping by the shown title, cut to 70 characters by the host
// check, lost a second question in one run and would merge two runs that share a title.
test("a second question in the same run is its own alert", () => {
  const q = (id: string, m: number) => ({ [`question:${id}`]: `A worker in "${A}" has waited ${m} min for an answer` });
  let r = step(step({}, q("qa", 30), min(0)).next, q("qa", 40), min(10));
  expect(r.mail?.body).toContain(`- ${q("qa", 40)["question:qa"]} (new)`);
  r = step(r.next, { ...q("qa", 50), ...q("qb", 30) }, min(20));
  expect(r.mail).toBeNull(); // qb has lasted one check
  r = step(r.next, { ...q("qa", 60), ...q("qb", 40) }, min(30));
  expect(r.mail?.body).toContain(`- ${q("qb", 40)["question:qb"]} (new)`);
  expect(r.mail?.body).not.toContain("waited 60 min");
});

test("a second stuck worker in the same run is its own alert", () => {
  const w = (id: string, m: number) => ({ [`worker:${id}`]: `An Orca worker in "${A}" is stuck: input for ${m} min` });
  let r = step(step({}, w("ctx_1", 30), min(0)).next, w("ctx_1", 40), min(10));
  expect(r.mail).not.toBeNull();
  r = step(step(r.next, { ...w("ctx_1", 50), ...w("ctx_2", 30) }, min(20)).next, { ...w("ctx_1", 60), ...w("ctx_2", 40) }, min(30));
  expect(r.mail?.body).toContain(`- ${w("ctx_2", 40)["worker:ctx_2"]} (new)`);
});

test("two runs that share a shown title are two incidents", () => {
  const T = "agent-annotate 2026-10-31: release 2.27.9, Answer later, long pages (s"; // already cut at 70
  let r = step(step({}, unread("m1", T, 30, "run_one"), min(0)).next, unread("m1", T, 40, "run_one"), min(10));
  expect(r.mail).not.toBeNull();
  const both = (m: number) => ({ ...unread("m1", T, m + 20, "run_one"), ...unread("m2", T, m, "run_two") });
  r = step(step(r.next, both(30), min(20)).next, both(40), min(30));
  expect(r.mail?.body).toContain(`- ${utext(T, 40, "run_two")} (new)`);
  expect(r.mail?.body).not.toContain("run_one");
});

test("unread lines without a Run id (the installed host check) are not grouped", () => {
  const old = { seen: { "unread:m1": 3 }, mailed: ["unread:m1"], mail_at: min(-60) };
  let r = step(old, { ...unread("m1", A, 50, null), ...unread("m2", A, 30, null) }, min(0));
  expect(r.mail).toBeNull(); // m1 was mailed by the old rule; m2 has lasted one check
  r = step(r.next, { ...unread("m1", A, 60, null), ...unread("m2", A, 40, null) }, min(10));
  expect(r.mail?.body).toContain(`- ${utext(A, 40, null)} (new)`); // no stable id: m2 keeps its own alert
  expect(r.mail?.body).not.toContain("unread for 60 min");
  // the old state of a host check that does send the id: what it mailed is not mailed again
  r = step(old, { ...unread("m1", A, 50), ...unread("m2", A, 30) }, min(0));
  r = step(r.next, { ...unread("m1", A, 60), ...unread("m2", A, 40) }, min(10));
  expect(r.mail).toBeNull();
});

// Host through watcher (agent-annotate-90ij, owner review of a276326): tests/host_feed.py runs the real
// host_backlog.py queues() on a fixture Orca sample; its problems go through hostProblems() into decide().
const HOST_FEED = new URL("../../tests/host_feed.py", import.meta.url).pathname;
const at = (t: number) => new Date(t).toISOString();
function host(world: object, t: number, stripRunIds = false): Record<string, string> {
  const r = Bun.spawnSync(["python3", HOST_FEED], { stdin: Buffer.from(JSON.stringify({ ...world, now: at(t) })) });
  if (r.exitCode !== 0) throw new Error(r.stderr.toString());
  let problems: Record<string, string> = JSON.parse(r.stdout.toString());
  // the host check before cb925dd sent no Run id: the same lines without the suffix
  if (stripRunIds) problems = Object.fromEntries(Object.entries(problems).map(([k, v]) => [k, v.replace(/ \(Run run_[\w-]+\)$/, "")]));
  return hostProblems({ at: at(t), problems }, t);
}
// checks every `every` minutes from min(0); world(t) is the Orca sample at t; returns each check's mail
function watch(world: (t: number) => object, checks: number, every = 10, state: object = {}, strip?: (i: number) => boolean) {
  const mails: { t: number; mail: { subject: string; body: string } | null }[] = [];
  for (let i = 0; i < checks; i++) {
    const t = min(i * every);
    const r = step(state, host(world(t), t, strip?.(i) ?? false), t);
    state = r.next;
    mails.push({ t, mail: r.mail });
  }
  return { mails, state };
}
const RUN_X = [{ id: "run_x", objective: "FLD new work" }];
const msg = (id: string, type: string, created: number, extra: object = {}) =>
  ({ id, type, created_at: at(created), run_id: "run_x", to_handle: "run:run_x", from_handle: "dispatch:ctx_w",
     read: 0, thread_id: id, payload: JSON.stringify({ dispatchId: "ctx_w" }), ...extra });
const WORKER_W = { dispatchId: "ctx_w", taskId: "task_w", runId: "run_x", terminalState: "active",
                   projection: { attention: { categories: [], requiresAction: false } } };

for (const type of ["question", "escalation"]) {
  test(`an unread ${type} to a Run already mailed for routine unread mail gets its own mail (host through watcher)`, () => {
    const world = (t: number) => ({ runs: RUN_X, workers: [WORKER_W],
      mail: [msg("s1", "status", min(-40), { from_handle: "run:run_y", payload: null }),
             ...(t >= min(20) ? [msg("q1", type, min(-15))] : [])] });
    const { mails } = watch(world, 4);
    expect(mails[1].mail?.body).toContain("unread for 50 min"); // the routine status, mailed once
    expect(mails[2].mail).toBeNull(); // q1 has lasted one check
    expect(mails[3].mail?.body).toContain("unread for 45 min"); // q1 is mailed on its own
    expect(mails[3].mail?.body).not.toContain("unread for 70 min");
  });
}

// the Python tests' lead_world: REPAIR-ROUNDS-LEAD at its prompt, its own child working
function leadWorld(t: number, mail: object[] = []) {
  const show = (dispatch: string, pane: string, creator: string | null, requires: boolean) => ({
    dispatch: { id: dispatch, status: "dispatched", assigneePaneKey: pane, creatorDispatchId: creator },
    projection: { stage: { activity: "working" }, liveness: { verdict: "live" },
                  evidence: { liveStatus: "fresh", lastObservedAt: t - 30e3 }, attention: { requiresAction: requires } },
    observation: { status: "live", exactWorker: true, agentWait: null }, terminal: { agentWait: null } });
  return { runs: [{ id: "run_x", objective: "FLD" }], mail,
    workers: [
      { dispatchId: "ctx_lead", taskId: "task_lead", runId: "run_x", agentTerminalHandle: "term_lead", terminalState: "active",
        projection: { taskId: "task_lead", parent: null, attention: { categories: ["input"], requiresAction: true } } },
      { dispatchId: "ctx_child", taskId: "task_child", runId: "run_x", terminalState: "active",
        projection: { parent: { taskId: "task_lead" }, attention: { categories: [], requiresAction: false } } }],
    shows: { ctx_lead: show("ctx_lead", "pane_lead", null, true), ctx_child: show("ctx_child", "pane_child", "ctx_lead", false) },
    agents: [{ paneKey: "pane_lead", state: "done" }, { paneKey: "pane_child", state: "working" }, { paneKey: "tab_c:leaf_c", state: "done" }],
    gates: [], run: { id: "run_x", coordinator_handle: "term_coord" },
    coordinator: { handle: "term_coord", tabId: "tab_c", leafId: "leaf_c", connected: true, orphaned: false, agentWait: null } };
}

test("a lead's question 'answered' on its thread to another dispatch keeps the lead's alert (host through watcher)", () => {
  const mail = [msg("q1", "question", min(-40), { from_handle: "dispatch:ctx_lead", read: 1, payload: JSON.stringify({ dispatchId: "ctx_lead" }) }),
                msg("s9", "status", min(-35), { from_handle: "run:run_x", to_handle: "dispatch:ctx_unrelated", thread_id: "q1", read: 1, payload: null })];
  const { mails } = watch((t) => leadWorld(t, mail), 2);
  expect(mails[1].mail?.body).toContain('An Orca worker in "FLD" is stuck: input (new)');
  // the same lead, its question answered to it by its Run: the flag is not actionable
  const answered = [mail[0], { ...mail[1], to_handle: "dispatch:ctx_lead" }];
  expect(watch((t) => leadWorld(t, answered), 2).mails.every((m) => m.mail === null)).toBe(true);
});

test("new problems every 5 h do not hold back a lasting worker's 6 h reminder (host through watcher)", () => {
  const stuck = { dispatchId: "ctx_p", taskId: "task_p", runId: "run_x", terminalState: "active",
                  projection: { attention: { categories: ["permission"], requiresAction: true } } };
  // a new routine message in a new Run every 5 h, each read 2 h later
  const world = (t: number) => ({ runs: [...RUN_X, ...[1, 2, 3].map((k) => ({ id: `run_k${k}`, objective: `Run k${k}` }))],
    workers: [stuck], mail: [1, 2, 3].filter((k) => t >= min(k * 300) && t < min(k * 300 + 120)).map((k) =>
      msg(`k${k}`, "status", min(k * 300 - 40), { run_id: `run_k${k}`, to_handle: `run:run_k${k}`, from_handle: "run:run_y", payload: null })) });
  const { mails } = watch(world, 27, 30); // 13 h
  const sent = mails.filter((m) => m.mail);
  const first = sent.find((m) => m.mail!.body.includes("is stuck: permission"))!;
  expect(first.t).toBe(min(30));
  const reminder = sent.find((m) => m.t >= first.t + 6 * 3600e3 && m.mail!.body.includes("is stuck: permission"));
  expect(reminder && reminder.t - first.t).toBeLessThanOrEqual(6.5 * 3600e3);
});

test("upgrading the watcher before the host does not mail the same message again (host through watcher)", () => {
  const world = (t: number) => ({ runs: RUN_X, workers: [],
    mail: [msg("s1", "status", min(-40), { from_handle: "run:run_y", payload: null }),
           ...(t >= min(20) ? [msg("s2", "status", min(-5), { from_handle: "run:run_y", payload: null })] : [])] });
  // checks 0-1: new watcher, old host (no Run id); checks 2-5: both new
  const { mails } = watch(world, 6, 10, {}, (i) => i < 2);
  expect(mails[1].mail?.body).toContain("unread for 50 min (new)");
  expect(mails.slice(2).map((m) => m.mail)).toEqual([null, null, null, null]); // s1 again, then s2 in a Run already mailed
});

test("passes on the host check's problems, and says when it goes quiet", () => {
  const send = { "send:rebex/rebex": "Your Send on the rebex/rebex page has waited 45 min for its agent to read it" };
  expect(hostProblems(JSON.stringify({ at: ago(8), problems: send }), now)).toEqual(send);
  expect(hostProblems({ at: ago(8), problems: {} }, now)).toEqual({});
  expect(hostProblems(JSON.stringify({ at: ago(40), problems: send }), now))
    .toEqual({ "host:quiet": "The M1Max host check (page Sends, Orca mail) has not reported for 40 min" });
  expect(Object.keys(hostProblems(null, now))).toEqual(["host:quiet"]);
  expect(Object.keys(hostProblems("not json", now))).toEqual(["host:quiet"]);
  expect(hostProblems({ at: "bad", problems: {} }, now))
    .toEqual({ "host:quiet": "The M1Max host check (page Sends, Orca mail) has not reported for an unknown number of min" });
});

test("mails each new failed root run of our schedules once, skipping cancels, others' jobs and old news", () => {
  // lists as jobs/completed/list?success=false&has_null_parent=true returns them, newest first
  const lists = {
    "u/chang/mac_daily_update": [{ id: "r2" }, { id: "r1" }],
    "f/ops/offmac_backup_daily": [{ id: "c3", canceled: true }],
    "f/fld_ops/down_alert_schedule": [{ id: "x" }], // FLD's: not ours
  };
  const first = newFailures(lists, undefined);
  expect(first.out).toEqual([]); // the first check only records
  expect(first.failed["u/chang/mac_daily_update"]).toEqual(["r2", "r1"]);
  expect(newFailures(lists, first.failed).out).toEqual([]); // already seen
  // two failures between checks are both mailed, even with a success in between (the list holds failures only)
  const later = newFailures({ ...lists, "u/chang/mac_daily_update": [{ id: "r4" }, { id: "r3" }, { id: "r2" }] }, first.failed);
  expect(later.out).toEqual([{ schedule: "u/chang/mac_daily_update", id: "r4" }, { schedule: "u/chang/mac_daily_update", id: "r3" }]);
  // a schedule never seen before (or the old one-id state) is seeded on its own, without mail
  const weekly = { "u/chang/windmill_weekly_update": [{ id: "old-id" }, { id: "older" }] };
  const legacy = newFailures({ ...weekly, "f/ops/offmac_backup_weekly": [{ id: "w1" }] },
    { "f/ops/offmac_backup_weekly": undefined, "u/chang/windmill_weekly_update": "old-id" });
  expect(legacy.out).toEqual([]);
  expect(newFailures({ ...weekly, "f/ops/offmac_backup_weekly": [{ id: "w2" }, { id: "w1" }] }, legacy.failed).out)
    .toEqual([{ schedule: "f/ops/offmac_backup_weekly", id: "w2" }]);
  // a shorter list (one id gone) then the full list again: nothing is mailed twice
  const shrunk = newFailures({ "u/chang/mac_daily_update": [{ id: "r4" }] }, later.failed);
  expect(newFailures({ "u/chang/mac_daily_update": [{ id: "r4" }, { id: "r3" }, { id: "r2" }] }, shrunk.failed).out).toEqual([]);
});

test("a failure mail leads with the error's first line and carries any backlog mail", () => {
  const notice = "Tailscale key of the M5 Max expires on 2026-12-14 (in 14 days). Renew: put a one-off auth key from the Tailscale admin console in Infisical";
  const m = failureMail([{ schedule: "u/chang/mac_daily_update", line: notice, url: "http://w/run/r4?workspace=chang" }],
    { subject: "Work is piling up: 1 problem", body: "- f/a" });
  expect(m.subject).toBe(notice.slice(0, 119) + "…");
  expect(m.body).toContain("u/chang/mac_daily_update failed: " + notice);
  expect(m.body).toContain("http://w/run/r4?workspace=chang");
  expect(m.body).toContain("Work is piling up: 1 problem\n- f/a");
});
