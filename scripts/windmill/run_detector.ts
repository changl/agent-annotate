// #295 fixture experiment only. The caller supplies complete pages, both schedule
// snapshots and the last result's state. A notice is data, with no delivery path.
type Job = {
  id: string;
  parent_job: string | null;
  created_at: string;
  script_path: string;
  schedule_path: string | null;
  args?: Record<string, unknown> | null;
};
type Schedule = { path: string; script_path: string; schedule: string; enabled: boolean; edited_at: string };
type Check = {
  now: number;
  pages: Job[][];
  listed: Schedule[];
  current: Schedule[];
  clears?: Record<string, number>;
};
type State = Record<string, { openedAt: number } | { clearedAt: number }>;

// From #239, for the six-field cron fixtures. Hours and days gate whole hours.
function perHour(cron: string) {
  const count = (field: string) => field.split(",").reduce((n, part) => {
    const [range, step] = part.split("/");
    const [a, b] = range === "*" ? [0, 59] : range.split("-").map(Number);
    const end = b ?? (step ? 59 : a);
    return n + Math.floor((end - a) / Number(step ?? 1)) + 1;
  }, 0);
  const [sec, min] = cron.trim().split(/\s+/);
  return count(sec) * count(min);
}

// As in #239, compare JSON independent of object key order. Never retain request data.
const canon = (v: unknown) => JSON.stringify(v, (_, x) => (x && typeof x === "object" && !Array.isArray(x)
  ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))) : x));

export function detect({ now, pages, listed, current, clears }: Check, state: State) {
  const next = { ...state };
  // One incident per source until explicitly cleared. Keep that cutoff even through an empty check.
  for (const [key, clearedAt] of Object.entries(clears ?? {})) {
    const last = next[key];
    if (clearedAt <= now && (!last || clearedAt >= ("openedAt" in last ? last.openedAt : last.clearedAt)))
      next[key] = { clearedAt };
  }

  const stable = new Map<string, { target: string; edited: number; limit: number }>();
  for (const s of listed) {
    const latest = current.find((x) => x.path === s.path);
    if (s.enabled && latest && canon(s) === canon(latest)) {
      stable.set(s.path, { target: s.script_path, edited: Date.parse(s.edited_at), limit: Math.max(6, 3 * perHour(s.schedule)) });
    }
  }

  const seen = new Set<string>();
  const counts = new Map<string, number>();
  const suspects = new Map<string, string>();
  for (const page of pages) for (const job of page) {
    if (!job.id || seen.has(job.id) || job.parent_job !== null) continue;
    seen.add(job.id);
    const at = Date.parse(job.created_at);
    if (!(at > now - 3600e3 && at <= now)) continue;
    const key = job.schedule_path === null ? job.script_path : `schedule:${job.schedule_path}`;
    const last = next[key];
    if (last && ("openedAt" in last || at <= last.clearedAt)) continue;

    let group: string, limit: number, evidence: string;
    if (job.schedule_path !== null) {
      const s = stable.get(job.schedule_path);
      if (!s || s.target !== job.script_path || !(at > s.edited)) continue;
      group = key;
      limit = s.limit;
      evidence = `root runs of ${s.target} from schedule ${job.schedule_path}`;
    } else {
      const args = job.args;
      if (key !== "f/uat/on_merge" || !args || typeof args !== "object" || Array.isArray(args) ||
          args.stuck === true || !Object.keys(args).length) continue;
      group = canon(args);
      limit = 8;
      evidence = `root runs of ${key} with the same request`;
    }
    const count = (counts.get(group) ?? 0) + 1;
    counts.set(group, count);
    if (count > limit) suspects.set(key, `${count} ${evidence} in the last hour (limit ${limit}).`);
  }

  for (const key of suspects.keys()) next[key] = { openedAt: now };
  const notice = suspects.size ? {
    to: "coordinator",
    text: `Suspected runaway. ${[...suspects.values()].join(" ")} Check the trigger. No changes made.`,
  } : null;
  return { next, notice };
}
