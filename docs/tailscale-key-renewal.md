# Renewing a Mac's Tailscale key

Key expiry stays on. Each Mac's node key lasts the tailnet's key period (180 days by default) and has to be renewed before it runs out, or that Mac drops off the tailnet. On 2026-11-30 the M1 Max 16 did exactly that.

## How you hear about it

The Windmill flow `u/chang/mac_daily_update` runs at 12:10 UTC. It reads every Mac's expiry from the M1 Max's own `tailscale status --json`, a read-only call that never touches the other Macs. A Mac sends one notice when its key is 14 calendar days from expiry, and one more at 3 days if the key still hasn't been renewed. Each notice fails that day's run once, and `f/ops/job_failed_notice` mails its first line, the notice, to the usage-audit Run. A renewed key has a new expiry date, so the count starts over. If the expiry can't be read, the run fails with that reason.

State is kept in `~/.local/state/daily-update/key-expiry.json` (Mac → expiry and the notices sent). The latest dates are in `key_expiry` in `fleet-last.json`.

## Renewal, least effort (not yet run on any Mac)

Renew the Mac with a one-off auth key, so the Mac re-registers by itself. Nobody has to approve a login link on that Mac, which matters because `--force-reauth` can take the Mac off the tailnet, and that is the only path to the M5 Max and the M1 Max 16 (both SSH and Orca pairing).

1. **Chang, once per renewal:** in the Tailscale admin console go to Settings → Keys → Generate auth key. Make it one-off (not reusable), not ephemeral, with no tags, because a tagged node turns key expiry off. A 1-day expiry is enough. Put it in Infisical; it is never pasted into chat or onto a page.
2. **A worker in an Orca terminal on that Mac:**
   1. Write the key to a 0600 file.
   2. Run `tailscale up --force-reauth --auth-key=file:<that file>`. Neither `--auth-key` nor `--force-reauth` counts as a setting. If any current setting differs from its default, `up` refuses, changes nothing, and prints the full command to use; re-run it with those flags.
   3. Move the key file to `~/attic`.
3. **Check from the M1 Max:**
   1. Run `shared/agents/orch-20261124/ts_key_expiry.sh`. The Mac should show online with a new expiry about 180 days out, and the same tailnet IP.
   2. Delete the used key in the admin console if it is still listed.

Order: the M1 Max first, because it is the local Mac and its dropping off doesn't strand anything. Then the M5 Max while Chang is with it, then the M1 Max 16.

Fallback, with nobody at the Mac: on the M1 Max only, run `tailscale up --force-reauth` without a key and approve the login link it prints in the M1 Max's own browser. On a remote Mac that link may be unreachable once the connection drops, so the fallback there needs Chang at its screen.

If a key has already expired: in the admin console, the machine's menu → "Temporarily extend key" gives 30 minutes, enough to run the steps above remotely.

## Never

- No `tailscale login`, `logout` or `switch`: `login` can add a second profile, which means a new node.
- No dry runs or "tests" against Tailscale state, and no `--reset`.
- Never disable key expiry.
- Changes to the M5 Max or the M1 Max 16 need Chang's yes for that change first.

Reference: Tailscale KB 1028, "Key expiry".
