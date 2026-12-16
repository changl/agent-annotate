# Numbered refresh experiment (#294, xbbv)

**Keep PR 270 parked.** The first changed poll after History saved nothing when
the preceding poll still named the partial page. Once the gate named the full
view, all six numbered polls were faster. History itself showed no consistent
gain. Next, test switching the gate's store URL when History adopts the full
view, including overlapping reads and rejected edits, before considering integration.

## Reproduce

Run `python3 -B scripts/bench_numbered_refresh.py --bench` with the project's
test dependencies. Omit `--bench` for the focused parity checks.
Measured on M1Max with Python 3.14.3 against
`9eee216af49ca47a05e3d559dc7aea95c718fbfd` for v143 submission
`54f64e35b20a700e16b0bcbd`. The comparison uses the same base handler
with and without the experiment. No PR 270 code runs.

The harness generates one page from `store_stress.make_page` under a 128 MiB
process lease and uses the bounded copier for each trial. It has 752 active and
750 archived cards, 20 versions and 20 saved rounds. Six pairs per scenario
alternate execution order. All 12 pairs matched on History, displayed store and
post-poll store. Each result also matched a fresh unmarked full read.

## Medians

Each cell shows baseline → numbered. CPU includes both the Python client and
loopback server. Bytes count encoded HTTP response bodies with gzip requested,
excluding headers. Small timing differences varied between pairs.

| Gate's store URL | Step | Wall ms | CPU ms | Bytes |
|---|---|---:|---:|---:|
| view=page | Complete History reads | 20.13 → 19.74 | 20.08 → 19.72 | 29,922 → 29,922 |
| view=page | Synthetic reply write | 7.89 → 8.08 | 7.97 → 8.13 | 0 → 0 |
| view=page | First changed poll | 43.50 → 43.68 | 43.03 → 43.43 | 30,278 → 30,278 |
| view=poll | Complete History reads | 20.10 → 20.77 | 20.06 → 20.75 | 29,922 → 29,922 |
| view=poll | Synthetic reply write | 7.99 → 8.09 | 8.10 → 8.16 | 0 → 0 |
| view=poll | First changed poll | 23.87 → 8.27 | 23.58 → 7.99 | 30,279 → 834 |

After warming the partial page and seven other reads, History includes the
marked full store, all of `/api/history`, decoding and preparing display state.
A synthetic JSON transaction appends one reply. Poll time includes `/api/poll`,
the store read, applying the response and fetching other changed reads.
Requests run serially. These measurements exclude rendering, network transit
outside loopback, timer scheduling, RSS and real reviewer actions.

The synthetic writer uses `store.write_json`, which clears the cold data's
document signature. When the gate still requested `view=page`, the server
rebalanced older cards. The harness verified a replaced comments file and
restored document signature. This untracked write invalidated the cursor
and correctly required a full 200. With `view=poll`, the gate returned the
current number directly and the client fetched only the changed anchor (226).
The two scenarios model different previous request lists. Their frequency in
the browser and behavior under other writer paths are unknown.

## Correctness and limits

A per-server epoch and increasing counter identify committed synthetic changes.
The last 16 entries hold serialized replacements for affected active and archived
anchor lists. Missing lists mean removal. The reader checks file metadata and
sequence continuity. There is no background page comparison. The display copies
the anchor maps and owns the group it edits. An earlier experiment copying
every card increased median History from 20.07 to 25.63 ms.

The focused run compares against full reads after each of 20 changes, holding a
simulated pending reply after change 7, rejecting it after 8 and checking the
restored draft and single persisted reply through 20. It also covers no change,
a 16-change batch, archive, deletion, eviction at 17, unknown and future cursors,
a marked read, untracked write, recovery and a fresh handler after restart.

This is a Python model with one writer and reader. The journal is in memory,
bounded by count only. It assumes published, explicitly numbered hot cards with
no hidden fields. Real writers would need to account for multi-anchor changes,
visibility, carry history and label changes, or invalidate the cursor.
The shell would need to isolate every editable object and handle late or
malformed responses safely. No browser, live copy, production integration,
concurrent writer, SQLite, or real send was exercised.
