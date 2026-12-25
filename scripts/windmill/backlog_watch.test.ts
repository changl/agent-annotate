// bun test scripts/windmill
import { afterEach, expect, setSystemTime, test } from "bun:test";
import * as watch from "./backlog_watch";
import { failureMail, main, newFailures, OURS } from "./backlog_watch";

const now = Date.parse("2026-11-26T07:30:00Z");
const ago = (min: number) => new Date(now - min * 60000).toISOString();

type Problems = Record<string, string>;
const realFetch = globalThis.fetch, realBase = process.env.BASE_URL;
afterEach(() => { globalThis.fetch = realFetch; setSystemTime(); });
afterEach(() => { if (realBase === undefined) delete process.env.BASE_URL; else process.env.BASE_URL = realBase; });
const TOKEN = "test-changbot-key";
const ROOM = 15_040; // variable.value is varchar(15040) in the running Windmill database

// The whole of main() with Windmill and AgentMail in memory: one check every 10 min, state as Windmill stores it.
// AgentMail's answer and the outcome of each state save can be set per check; `sent` is what AgentMail accepted.
function world(state?: object) {
  const w = { state: state && JSON.stringify(state), sent: [] as { subject: string; text: string }[], tries: 0, at: now, probe: {} as object,
    failed: {} as Record<string, { id: string; line?: string }[]>, tooLong: 0,
    async check(host: Problems | string, { mail = "ok", saves = [] }: { mail?: string; saves?: string[] } = {}, dry = false) {
      setSystemTime(new Date(w.at));
      saves = [...saves];
      const report = typeof host === "string" ? host : JSON.stringify({ at: new Date(w.at).toISOString(), problems: host });
      const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
      globalThis.fetch = (async (url: string, init: any = {}) => {
        const at = new URL(url);
        if (at.host === "api.agentmail.to") {
          if (mail === "no network") throw new Error("Unable to connect");
          if (!init.body) { w.probe = { url, ...init }; return json({}, 404); }
          w.tries++;
          if (mail === "refused") return json({}, 429);
          if (mail === "redirect") // fetch follows it unless told not to, and finds a page
            return init.redirect ? new Response("", { status: 302 }) : new Response("<html>", { status: 200 });
          const { subject, text } = JSON.parse(init.body);
          w.sent.push({ subject, text });
          if (mail === "answer lost") throw new Error("connection reset");
          return json({ message_id: mail === "echo" ? { seen: TOKEN } : "m1" });
        }
        if (/variables\/(update|create)/.test(at.pathname)) {
          const outcome = saves.shift() ?? "ok", { value } = JSON.parse(init.body);
          if (value.length > ROOM) { w.tooLong++; return json("value too long for type character varying(15040)", 400); }
          if (outcome !== "refused") w.state = value;
          if (outcome !== "ok") throw new Error("save " + outcome);
          return json("ok");
        }
        if (at.pathname.endsWith("/f/ops/backlog_watch_state")) return w.state ? json(w.state) : json("none", 404);
        if (at.pathname.endsWith("/f/ops/host_backlog")) return json(report);
        if (at.pathname.endsWith("/f/ops/agentmail_changbot")) return json(mail === "no key" ? "" : TOKEN, mail === "no key" ? 500 : 200);
        if (at.pathname.endsWith("/jobs/queue/list")) return json([]); // the live version asks for these two
        if (at.pathname.endsWith("/schedules/list")) return json(OURS.map((path) => ({ path, enabled: false })));
        if (at.pathname.endsWith("/jobs/completed/list")) return json(w.failed[at.searchParams.get("schedule_path")!] ?? []);
        if (at.pathname.includes("/jobs_u/get/")) {
          const id = at.pathname.split("/").at(-1);
          return json({ result: { error: { message: Object.values(w.failed).flat().find((r) => r.id === id)?.line ?? "boom " + id } } });
        }
        throw new Error("not stubbed: " + url);
      }) as any;
      process.env.BASE_URL = "http://windmill.example.invalid";
      try { return await main(dry); } catch (e) { return String(e); } finally { w.at += 600e3; }
    },
    // how many accepted mails name this problem
    count: (text: string) => w.sent.filter((m) => m.text.includes(text)).length };
  return w;
}
const mails = async (checks: Problems[], state?: object) => {
  const w = world(state);
  for (const problems of checks) await w.check(problems);
  return w.sent;
};
const A = { "permission:ctx_a": "An Orca worker is stuck: permission for 60 min" };
const B = { "send:reviews/b#1": "Your Send on the reviews/b page has waited 43 min for its agent to read it" };
const BUSY = { "busy:M1Max16": "The M1Max16 has been over its limits" };
const [a, b] = [A["permission:ctx_a"], B["send:reviews/b#1"]];

test("a lead's problem that is still in an old host report is neither mailed nor kept", async () => {
  const w = world();
  for (const p of [BUSY, BUSY, { ...B, ...BUSY }, { ...B, ...BUSY }]) await w.check(p);
  expect(w.sent.length).toBe(1);
  expect(w.sent[0].text).not.toMatch(/M1Max16|mailed before/);
  expect(w.state).not.toContain("busy:");
});

test("finding 2: a second unread Send on the same page is mailed too, also after the first was read; two at once share a mail", async () => {
  const second = { "send:reviews/b#2": "Your Send on the reviews/b page has waited 31 min" };
  let w = world();
  for (const p of [B, B, second, second]) await w.check(p);
  expect(w.sent.length).toBe(2);
  w = world();
  for (const p of [{ ...B, ...second }, { ...B, ...second }]) await w.check(p);
  expect([w.sent.length, w.count(b), w.count(second["send:reviews/b#2"])]).toEqual([1, 1, 1]);
});

test("finding 3: what the live version left waiting for a mail is dropped unless it is Chang's and still open", async () => {
  const w = world({ problems: { "busy:M1Max16": true, "long:j1": { text: "waiting for AgentMail" }, "wait:f/a": 0, "send:old": 0,
    ...Object.fromEntries(Array.from({ length: 320 }, (_, i) => [`unread:m${i}`, 0])), "permission:ctx_a": { text: "old" } }, owe_clear: true });
  await w.check(A);
  expect([w.sent, Object.keys(JSON.parse(w.state!).problems)]).toEqual([[], Object.keys(A)]);
  await w.check(A);
  await w.check({});
  expect([w.sent.length, w.count(a)]).toEqual([1, 1]);
});

test("finding 8: a silent host check fails the run from the second check on, and Chang is not mailed", async () => {
  const w = world();
  expect(await w.check("")).toBeObject();
  expect(await w.check("")).toContain("The M1Max host check has not reported");
  expect(await w.check("")).toContain("The M1Max host check has not reported");
  expect(await w.check({})).toBeObject();
  expect(await w.check("")).toBeObject(); // the count starts again
  // it does not hold back a failure mail that is due in the same run
  w.failed[OURS[0]] = [{ id: "r1" }];
  expect(await w.check("")).toContain("The M1Max host check has not reported");
  expect([w.sent.length, w.count("run/r1")]).toEqual([1, 1]);
});

test("reads the host's report, and says when it is quiet", () => {
  const { hostReport } = watch as any;
  const report = (at: string, more: object = { problems: B }) => ({ at, ...more });
  expect(hostReport(JSON.stringify(report(ago(8))), now)).toEqual(report(ago(8)));
  expect(hostReport(report(ago(8), { problems: {} }), now).problems).toEqual({});
  expect(hostReport(report(ago(-2)), now).problems).toEqual(B); // two clocks a little apart
  expect(hostReport(report(ago(40)), now)).toContain("has not reported for 40 min");
  // a report from the future would stay fresh for good, and one without its problems is not a report that all is well
  for (const bad of [null, "not json", report("bad"), report(ago(-600)), report(ago(8), {}), report(ago(8), { problems: null }), report(ago(8), { problems: ["x"] })])
    expect(hostReport(bad, now)).toBeString();
});

test("a check that could not see a problem neither ends it nor starts it again", async () => {
  const page = { "send:demo project 01/v 1#d1": "Your Send on that page has waited 45 min" };
  const unread = (blind: string) => ({ [blind]: "not read" });
  for (const [seen, blind] of [[A, unread("orca:unreadable")], [page, unread("page:demo project 01/v 1")], [A, ""], [page, ""],
    [page, "left out"]] as [Problems, Problems | string][]) {
    const [text] = Object.values(seen);
    for (const checks of [[seen, seen, blind, blind, seen, seen, seen], [seen, blind, seen, blind, seen]]) {
      const w = world();
      for (const p of checks) await w.check(p === "left out" ? JSON.stringify({ at: new Date(w.at).toISOString(), problems: {}, left_out: 1 }) : p);
      expect([blind, w.count(text)]).toEqual([blind, 1]);
    }
  }
});

test("a good read of the rest still ends a problem while another source is unread", async () => {
  for (const [seen, blind] of [[A, "page:p/a"], [{ "send:p/a#1": "Your Send" }, "page:p/ab"], [{ "send:p/a#1": "Your Send" }, "orca:unreadable"]] as [Problems, string][]) {
    const w = world(), [text] = Object.values(seen);
    for (const p of [seen, seen, { [blind]: "not read" }, seen, seen]) await w.check(p as Problems);
    expect([blind, w.count(text)]).toEqual([blind, 2]);
  }
});

test("a mail AgentMail refuses is tried at every check and never given up; one that ended meanwhile needs no mail", async () => {
  for (const mail of ["refused", "redirect", "no key"]) {
    const w = world();
    await w.check(A);
    for (let i = 0; i < 6; i++) await w.check(A, { mail });
    expect(w.sent).toEqual([]);
    for (let i = 0; i < 3; i++) await w.check(A);
    expect([mail, w.count(a)]).toEqual([mail, 1]);
  }
  const w = world();
  for (const [p, mail] of [[A, "ok"], [A, "refused"], [{}, "ok"], [A, "ok"]] as [Problems, string][]) await w.check(p, { mail });
  expect(w.sent).toEqual([]);
  await w.check(A); // back, and new again
  expect(w.count(a)).toBe(1);
  // still waiting while the host cannot see it: mailed when it can, with its text
  const v = world();
  await v.check(A);
  await v.check(A, { mail: "refused" });
  await v.check({ "orca:unreadable": "not read" });
  expect(v.sent).toEqual([]);
  await v.check(A);
  expect(v.count(a)).toBe(1);
});

test("finding 5: a lost answer repeats a mail, three sends at most; then it stays marked and shows in the result", async () => {
  const w = world();
  await w.check(A);
  await w.check(A, { mail: "answer lost" });
  for (let i = 0; i < 3; i++) await w.check(A);
  expect(w.count(a)).toBe(2);
  const v = world();
  await v.check(A);
  for (let i = 0; i < 6; i++) await v.check(A, { mail: "answer lost" });
  expect(v.count(a)).toBe(3);
  expect((await v.check(A) as any).unanswered).toEqual(Object.keys(A));
  // a new Send is not held back by it, and the failed runs of our schedules have the same limit
  for (let i = 0; i < 2; i++) await v.check({ ...A, ...B });
  expect([v.count(a), v.count(b)]).toEqual([3, 1]);
  v.failed[OURS[0]] = [{ id: "r1" }];
  for (let i = 0; i < 6; i++) await v.check({}, { mail: "answer lost" });
  expect(v.count("run/r1")).toBe(3);
  v.failed[OURS[0]] = [{ id: "r2" }, { id: "r1" }];
  await v.check({}, { mail: "answer lost" });
  for (let i = 0; i < 3; i++) await v.check({});
  expect([v.count("run/r1"), v.count("run/r2")]).toEqual([3, 2]);
  v.failed[OURS[0]] = [{ id: "r3" }, { id: "r2" }, { id: "r1" }];
  for (let i = 0; i < 8; i++) await v.check({}, { mail: i % 2 ? "refused" : "answer lost" }); // a refusal does not reset the count
  expect(v.count("run/r3")).toBe(3);
});

test("three checks without network are not lost answers: the mail goes out once when it is back", async () => {
  const w = world();
  await w.check(A);
  for (let i = 0; i < 3; i++) expect(await w.check(A, { mail: "no network" })).toContain("Unable to connect");
  expect(w.tries).toBe(0);
  for (let i = 0; i < 3; i++) await w.check(A);
  expect([w.sent.length, w.count(a)]).toEqual([1, 1]);
  expect(w.probe).toEqual({ url: "https://api.agentmail.to/", signal: expect.any(AbortSignal) }); // no key, no data
});

test("without a saved state nothing is mailed; one lost save repeats a mail at most once", async () => {
  for (const [saves, times] of [[["refused"], 1], [["lost"], 1], [["ok", "refused"], 2], [["ok", "lost"], 1]] as [string[], number][]) {
    const w = world();
    await w.check(A);
    await w.check(A, { saves });
    expect([saves, w.count(a)]).toEqual([saves, saves[0] === "ok" ? 1 : 0]);
    for (let i = 0; i < 5; i++) await w.check(A);
    expect([saves, w.count(a)]).toEqual([saves, times]);
  }
});

test("mails each problem once when it lasts two checks, and nothing when clear", async () => {
  const w = world(), C = { "send:reviews/c": "Your Send on the reviews/c page" };
  await w.check(A);
  expect(w.sent).toEqual([]); // a single check is not yet a backlog
  await w.check(A);
  expect(w.count(a)).toBe(1);
  expect(w.sent[0].text).toContain("open for 60 min (its coordinator is reminded at 30)"); // matches host_backlog.py
  await w.check(A);
  await w.check({ ...A, ...C }); // the new one has lasted only one check
  expect(w.sent.length).toBe(1); // unchanged: no repeat
  await w.check({ ...A, ...C });
  expect([w.sent.length, w.count(a), w.count(C["send:reviews/c"])]).toEqual([2, 1, 1]); // only what is new
  expect(w.sent[1].text).toContain("1 mailed before and still open");
  expect(w.sent.map((m) => m.subject)).toEqual(Array(2).fill("Work is piling up: 1 new problem"));
  w.at += 6 * 3600e3;
  await w.check({ ...A, ...C });
  expect(w.sent.length).toBe(2); // unchanged 6 h later: no reminder
  await w.check({});
  await w.check({});
  expect(w.sent.length).toBe(2);
});

test("no mail when problems end, also not for one seen once", async () => {
  const sent = await mails([A, A, B, B, {}, A, {}, {}]); // A clears as B appears; at the end A returns for one check
  expect(sent.map((m) => m.text.includes(a) ? "a" : m.text.includes(b) ? "b" : m.subject)).toEqual(["a", "b"]);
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

test("a stuck worker is mailed once in two days, and not again inside other mails", async () => {
  const checks = Array.from({ length: 288 }, (_, i) => (i % 36 > 30 ? { ...A, ...B } : A)); // 8 busy spells
  const sent = await mails(checks);
  expect(sent.filter((m) => m.text.includes(a)).length).toBe(1);
  expect(sent.length).toBe(9); // the worker, then one per busy spell
});

test("a problem that ended and came back is mailed again", async () => {
  expect((await mails([A, A, B, A, A, A])).filter((m) => m.text.includes(a)).length).toBe(2); // B never confirmed
  expect((await mails([A, A, B, B, A, A])).filter((m) => m.text.includes(a)).length).toBe(2);
});

test("a failed run of our schedules waits for AgentMail too, with the problems beside it", async () => {
  const w = world(), [schedule] = OURS;
  await w.check(A);
  w.failed[schedule] = [{ id: "r1" }];
  await w.check(A, { mail: "refused" });
  expect(w.state).not.toContain("r1"); // not known yet, so the next check finds it again
  await w.check(A);
  await w.check(A);
  expect(w.sent.map((m) => m.subject)).toEqual(["boom r1"]);
  expect([w.count("run/r1"), w.count(a)]).toEqual([1, 1]);
  w.failed[schedule] = [{ id: "r2" }, { id: "r1" }];
  await w.check(A);
  await w.check({});
  expect(w.sent.map((m) => m.subject)).toEqual(["boom r1", "boom r2"]);
  expect([w.count("run/r1"), w.count(a)]).toEqual([1, 1]);
  // a failed run mailed on its own, after A ended
  for (const p of [A, A]) await w.check(p);
  w.failed[schedule] = [{ id: "r3" }];
  await w.check(B);
  await w.check({});
  expect(w.sent.slice(2).map((m) => m.subject)).toEqual(["Work is piling up: 1 new problem", "boom r3"]);
  // a schedule first seen while another's failure waits is recorded all the same, so its next failure is mailed
  const v = world({ failed: { [schedule]: [] } });
  v.failed[schedule] = [{ id: "s1" }];
  await v.check({}, { mail: "refused" });
  v.failed[OURS[1]] = [{ id: "s2" }];
  await v.check({});
  expect([v.count("run/s1"), v.count("run/s2")]).toEqual([1, 1]);
});

test("the result keeps only a plain id from AgentMail, and a dry run stores and sends nothing", async () => {
  const w = world();
  await w.check(A);
  const before = w.state;
  const dry = await w.check(A, {}, true) as any;
  expect([w.state, w.tries, dry.mail.body.includes(a)]).toEqual([before, 0, true]);
  expect(JSON.stringify(await w.check(A, { mail: "echo" }))).not.toContain(TOKEN);
  expect(w.count(a)).toBe(1);
});

test("two 8,700-character failures waiting through a 26 h outage: both mailed once, and the watch goes on", async () => {
  const w = world({ failed: { [OURS[0]]: [] } }), line = (id: string) => `${id} ${"x".repeat(8700)}`;
  for (let i = 0; i < 156; i++) {
    if (i === 3) w.failed[OURS[0]] = [{ id: "day1", line: line("day1") }];
    if (i === 147) w.failed[OURS[0]] = [{ id: "day2", line: line("day2") }, { id: "day1", line: line("day1") }];
    await w.check(i > 150 ? A : {}, { mail: "refused" });
  }
  for (let i = 0; i < 6; i++) await w.check(A);
  expect([w.tooLong, w.sent.length, w.count("run/day1"), w.count("run/day2"), w.count(a)]).toEqual([0, 1, 1, 1, 1]);
  expect(w.sent[0].text).toContain(line("day1")); // the mail has the whole line
  await w.check({});
  expect(w.sent.length).toBe(1); // nothing when it clears
});

test("the state keeps no text of a mailed or unconfirmed problem, and a short one of a waiting problem", async () => {
  const w = world(), long = { "send:y": "y".repeat(5000) };
  await w.check(long);
  expect(w.state).not.toContain("yy");
  await w.check(long, { mail: "refused" });
  expect(w.state!.length).toBeLessThan(400);
  await w.check(long);
  expect(w.state).not.toContain("yy");
  expect(w.sent[0].text).toContain("y".repeat(5000)); // the mail is not cut while the problem is still there
});

// host_backlog.py's own report of these problems, as it would save it
const hostReport = (problems: Problems, at: number) => {
  const done = Bun.spawnSync(["python3", "-I", "-B", "-c", "import importlib.util, json, sys\n" +
    "s = importlib.util.spec_from_file_location('hb', sys.argv[1]); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n" +
    "print(m.report(sys.argv[2], json.load(sys.stdin), ['unread:m1'] * 30))", `${import.meta.dir}/../host_backlog.py`, new Date(at).toISOString()],
    { stdin: Buffer.from(JSON.stringify(problems)) });
  const value = done.stdout.toString().trim();
  if (done.exitCode !== 0 || value.length > ROOM) throw new Error(`host report: ${value.length} characters ${done.stderr}`);
  return value;
};

test("both files: 300 unread Sends: every value fits, each is mailed at most once, and the rest once there is room", async () => {
  const pile = (n: number, from = 0): Problems => Object.fromEntries(Array.from({ length: n }, (_, i) => [
    `send:demo project 01/v 1#${String(i + from).padStart(24, "0")}`, `Send ${i + from}. on the demo project 01/v 1 page has waited 45 min for its agent to read it`]));
  const ids = Array.from({ length: 40 }, (_, i) => `00000000-0000-0000-0000-0000000000${i + 10}`); // the most the code keeps
  const w = world({ failed: Object.fromEntries(OURS.map((p) => [p, ids])) });
  const counts = () => Array.from({ length: 300 }, (_, i) => w.count(`Send ${i}. `));
  for (let i = 0; i < 5; i++) await w.check(hostReport({ ...pile(300), ...BUSY }, w.at));
  const named = counts().filter((c) => c === 1).length;
  expect(named).toBeGreaterThan(60);
  expect([w.sent.length, Math.max(...counts())]).toEqual([1, 1]);
  for (let i = 0; i < 4; i++) await w.check(hostReport(pile(60, 240), w.at));
  expect(counts().slice(240)).toEqual(Array(60).fill(1));
  expect([w.sent.length, w.tooLong, w.state!.includes("busy")]).toEqual([2, 0, false]);
}, 30_000);

test("the state drops what the host cannot show before what is open when it does not fit", async () => {
  const problems = Object.fromEntries(Array.from({ length: 700 }, (_, i) => [`send:gone/page#${i}`, true]));
  const w = world({ problems });
  await w.check({ ...B, "page:gone/page": "not read" });
  expect([w.tooLong, w.state!.length > ROOM - 100, w.state!.includes("reviews/b#1")]).toEqual([0, true, true]);
});
