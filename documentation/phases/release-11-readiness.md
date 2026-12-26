# Release readiness 11 — what is shown, what is not (2026-12-26)

Evidence only: nothing was tagged, published, signed or installed. Checkout: the session
branch `viccc/vigilant-allen-xlx61x` on top of `main` = `v0.9.8` = `a50f7c9`. Environment:
Linux container, Python 3.13.18, `pip install -e ".[dev]"` (pipecat-ai 1.19.0; the lock has
1.18.0), Playwright 1.63.0 with the container's Chromium, Xvfb. Installed package metadata
says 0.9.8, the same as `pyproject.toml` (now a test). **No Windows PC, installer, phone or
Android device was available**: nothing about installed behaviour is verified.

## 1. The incoming Growth report

| Claim | Reported revision | Found here | Disposition |
|---|---|---|---|
| Growth 3: workshop validator, cancellation, ledger identity | `105b59b` | commit not in the repository or on GitHub | **Missing** (cannot be reviewed) |
| Growth 4: desktop Keep binding, publisher rehearsal, rollback | `562f407` | not present | **Missing** |
| Growth 5: worker lease, expiry, export restrictions, `secrets` permission | `1c1abdb` | not present; main's `plugins/growth/plugin.json` asks only for `maintenance` | **Missing** |
| Growth 6: learning test fix, optional plugins, Scout | `ddf4dad` | not present; `tests/test_growth_learning.py`, `tests/test_growth_models.py` do not exist | **Missing** |
| 7A hub design documents | `4fbafca` | not present | **Missing** |
| Full run 3,826 passed / 3 failed | `e14ad01` | not present | **Not reproduced** |
| Growth in Settings on the current release | main | `fb55a59` "Give Growth its group on the settings page": watcher, ideas, purse, report, room UI | **Verified** (step 1 only) |
| Independent Growth budget | main | `tests/test_spend_and_route.py` (03) | **Verified** on main's purse; no ledger exists to test replay |

Searching main for later Growth controls elsewhere (`workshop`, `scout`, `lease`, `publisher`,
`patches.py`, `runner.py`, `remote.py`) finds no such Growth code: main has the local room only.

## 2. Deployment paths

| Path | State |
|---|---|
| Python dev environment | ✔ metadata equals the checkout (test); the false pass from a leftover `jarvis.egg-info` is described in the notes of assignment 00 |
| edge-tts | ✔ the inner functions `voice/edge.py` uses exist in 7.4.2 and the pin `<7.4.3` holds (test); without a prepared socket the ordinary way speaks (test) |
| Windows bundle (`jarvis.spec`, installer, first run offline) | **unverified** (needs Windows) |
| Android app that goes along | the release workflow now runs `scripts/check_phone_app.py`: exactly one `Jarvis-<x.y.z>.apk`, not newer than the release, with its SHA-256 printed. The signature is **not** checked there; the workflow change itself is **not run** (needs a tag build) |
| Update, backup, restore | existing tests pass (`test_updates.py`, `test_housekeeping.py`: 225 passed, 6 Windows-only skips); a real update on a disposable Windows was **not done** |

## 3. Gates

| Gate | State | Evidence |
|---|---|---|
| Unit and fake integration | green on Linux | fast suite at each step (latest complete run: see the final report); changed expectations are listed per assignment (02: four, 01: two) |
| Desktop preview | partly | Chromium only: 800–1440 px for the new look (05), fault states (08); no Windows webview, no 150 % scaling, packaged assets unchecked |
| Voice and speed | **unverified** | synthetic only (01, 04); "Why was this slow?" and the turn endings now collect what a run on the PC needs |
| Background durability | partly | repeated engine start/stop leaves no coroutine behind (test); memory after long runs unmeasured |
| Phone | partly | browser live test and fallback pass (10); Android unit tests not run (no SDK); device **pending** |
| Privacy and money | green in tests | local-only speech (02), Growth apart from the limit (03), no new destination anywhere |
| Release rehearsal | **unverified** | needs a disposable Windows |

Blocking by the assignment's own rule (privacy regression, unintended action, repeated charge,
lost records, cannot stop): none found in what could be tested. Hardware and Windows are not
certified by any of it.

## 4. The warnings

`coroutine 'VoiceEngine._publish_reply' was never awaited` and `'EventBus.publish' was never
awaited` came from tests (`test_follow_up.py`, `test_work.py`, others using the `engine`
fixture): the fixture stopped and closed the engine's loop while a reply was still scheduled
on it. The engine itself was not at fault. The fixture now ends what is scheduled before it
closes the loop (`settle` in `tests/test_engine.py`), and a test starts and stops an engine ten
times with a reply on its way and expects no such warning. The third one
(`FrameProcessor.__process_frame_task_handler`, once, in `tests/test_reply_cache.py`) is
Pipecat's own task and was left.

## 5. Open risks

1. Everything about the real voice path (recognition, online speech, Bluetooth, sleep/wake).
2. `tests/test_phone_listens.py` hangs about one run in six at the close of its event loop
   (also on unchanged `a50f7c9`).
3. pipecat-ai 1.19.0 warns that `write_audio_frame` goes away in 2.0 (`voice/echo.py`).
4. The Growth stack (3–6, 7A) is unreviewed.

## Roll back

`scripts/check_phone_app.py` and its line in `.github/workflows/release.yml` (the old line was
`if (-not (Test-Path phone\Jarvis-*.apk)) { exit 1 }`); `settle` in `tests/test_engine.py`;
`tests/test_release_evidence.py`.
