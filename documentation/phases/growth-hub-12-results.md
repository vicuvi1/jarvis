# Growth safeguards and the hub 12 — what could be checked without the Growth branches (2026-12-26)

Start: the commit of release 11 on the session branch. Stand-in devices, a stand-in model,
throwaway databases. No network, no provider, no Docker, no host.

## Stages A–D: blocked

The Growth work to validate (`ddf4dad` and its parents, the 39 flagged files of 805,
`plugins/growth/patches.py`, `runner.py`, `remote.py`, `workshop_worker/`, the `secrets`
permission in Growth's manifest) is **not in this repository and not on GitHub**, and no
computer of the owner's is attached. So:

| Stage | State |
|---|---|
| A. The 39 blocked files, the `secrets` permission, the reported fixes | **blocked**: nothing to inspect. On main, `plugins/growth/plugin.json` asks only for `maintenance`; Growth is not among the 12 plugins with `secrets` |
| B. The workshop in Docker | **blocked** (no code; Docker not checked). The two timer misses it could have used as a first real defect are already fixed (speed 01): record "already resolved" and pick another case |
| C. Desktop Keep and optional skills | **blocked** |
| D. Worker operation, leases | **blocked / unapproved** |

Recommendation unchanged from assignment 00: push the five branches (or attach the PC) and
this assignment can be done as written. Nothing was rebuilt in their place.

## Stage E: the hub, checked on main

| Claim | Checked | Result |
|---|---|---|
| 61 manifests, all enabled by default | counted | ✔ 61 of 61 |
| `JarvisHub.start` loads every plugin | read (`core/hub.py`) | ✔ `load_all()` |
| One shared picture slot for all devices | two made-up devices | ✔ confirmed and **fixed**: a picture shared by one phone went with the next question of any device or of Telegram. It now waits for the session that shared it (the phone's device id, `"telegram"`), for 5 minutes |
| `Devices.find` checks revocation, returns `can_approve`, no token age | read and tested | ✔ as claimed. A token has no age: written down as a test so that changing it is a decision |
| Rights by endpoint | read | approvals need `can_approve` **and** the setting `phone_approvals` **and** the PIN (`plugins/companion/plugin.py`); the other endpoints need a paired, unrevoked token; control actions are in `TAPS` or `NEEDS_PIN`. No per-device rights beyond `can_approve` exist |
| Restoring an older backup after unpairing | throwaway data | ✔ **risk confirmed and closed**: the older backup paired the phone again. `scripts/restore.py` now unpairs every phone in the restored data and says so (pairing again takes one code) |
| One active Telegram consumer | not tested | unverified |

H01–H10 of the hub design remain unverified: the design documents (`4fbafca`) are not here.

## The eight owner decisions

Host, pilot service, retention, region, acceptable downtime and loss, recovery method, monthly
budget, permitted readers: all open, none assumed. **No hosting expense is recommended yet.**
The first candidate after approval stays a read-only health check with the PC asleep.

## Tests

7 new tests in `tests/test_hub_devices.py`; the existing hub tests pass unchanged.

## Roll back

Picture: `_shared_pictures` in `core/hub.py` and the `"session"` key in
`plugins/companion/plugin.py` and `plugins/telegram/plugin.py`. Restore: `unpair_restored_phones`
in `core/backup.py` and its call in `scripts/restore.py`. Each alone.
