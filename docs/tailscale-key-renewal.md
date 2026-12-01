# Renewing a Mac's Tailscale key

Key expiry stays on. Each Mac's node key lasts the tailnet's key period (180 days by default) and has to be renewed before it runs out, or that Mac drops off the tailnet. On 2026-11-30 the M1 Max 16 did exactly that.

## How you hear about it

The Windmill flow `u/chang/mac_daily_update` runs daily at 04:10 America/Los_Angeles (12:10 UTC in winter, 11:10 in summer). It reads every Mac's expiry from the M1 Max's own `tailscale status --json`, a read-only call that never touches the other Macs. A Mac sends one notice when its key is 14 calendar days from expiry, and one more at 3 days if the key still hasn't been renewed. Each notice fails that day's run once. Within about 10 minutes, at its next check, `f/ops/backlog_watch` emails Chang from changbot@agentmail.to. The subject is the notice, shortened to 120 characters, and the full notice is in the body. A renewed key has a new expiry date, so the count starts over.

Every day that the M1 Max's own Tailscale can't be read, or isn't on the tailnet (logged out or expired), the run fails with that reason. A check-only run (`--check`) lists the notices due, under `notices_due` in `fleet-last.json`, without failing, mailing or using them up. A Mac missing from the status still gets its notices from the last expiry seen. When two nodes share a name, the notice names the node ID. Each failed run is emailed once. Failures found in the same check share one email, under the first one's subject.

State is kept in `~/.local/state/daily-update/key-expiry.json`, keyed by stable node ID, with each Mac's name, expiry and the notices sent. A Mac missing from one day's status keeps its history. The latest dates are in `key_expiry` in `fleet-last.json`.

## Renewal, least effort (not yet run on any Mac)

Renew the Mac with a one-off auth key, so the Mac re-registers by itself. Nobody has to approve a login link on that Mac, which matters because `--force-reauth` can take the Mac off the tailnet, and that is the only path to the M5 Max and the M1 Max 16 (both SSH and Orca pairing).

Before renewing the M5 Max or the M1 Max 16, line up a way in that doesn't go through the tailnet: Chang at its screen. The local network alone doesn't count, because SSH only accepts tailnet addresses. If the run fails, the Mac stays off the tailnet until someone reaches it that way, as the M1 Max 16 did on 2026-11-30.

1. **Chang, once per renewal:** in the Tailscale admin console go to Settings → Keys → Generate auth key. Make it one-off (not reusable), not ephemeral, with no tags, because a tagged node turns key expiry off. A 1-day expiry is enough. Put it in Infisical; it is never pasted into chat or onto a page.
2. **A worker in an Orca terminal on that Mac:**
   1. Write the key to a 0600 file.
   2. Run `tailscale up --force-reauth --auth-key=file:<that file>`. Neither `--auth-key` nor `--force-reauth` counts as a setting. If any current setting differs from its default, `up` refuses, changes nothing, and prints the full command to use; re-run it with those flags.
   3. Move the key file to `~/attic`.
3. **Check from the M1 Max:**
   1. Before step 2, note that Mac's `ID` and `TailscaleIPs` from `tailscale status --json`, which is read-only.
   2. Afterwards, `shared/agents/orch-20261124/ts_key_expiry.sh` should show the Mac online with a new expiry about 180 days out, and `tailscale status --json` should show the same `ID` and IPs.
   3. Revoke the key in the admin console whether the run worked or not, so the copy in the attic can't be used.
   4. After renewing the M1 Max, open the URLs people actually use: the annotate page links and the Funnel tunnel. If its tailnet name changed, those links break even though Serve answers under the new name.

Order: the M1 Max first, because it is the local Mac and its dropping off doesn't strand anything. Then the M5 Max while Chang is with it, then the M1 Max 16 with someone able to reach it.

Fallback, with nobody at the Mac: on the M1 Max only, run `tailscale up --force-reauth` without a key and approve the login link it prints in the M1 Max's own browser. On a remote Mac that link may be unreachable once the connection drops, so the fallback there needs Chang at its screen.

If a key has already expired: in the admin console, the machine's menu → "Temporarily extend key" gives 30 minutes, enough to bring it back for the steps above. The rule about a way in still applies.

## Never

- No `tailscale login`, `logout` or `switch`: `login` can add a second profile, which means a new node.
- No dry runs or "tests" against Tailscale state, and no `--reset`.
- Never disable key expiry.
- Changes to the M5 Max or the M1 Max 16 need Chang's yes for that change first.

Reference: Tailscale KB 1028, "Key expiry".
