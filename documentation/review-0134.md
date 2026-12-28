# Jarvis 0.13.4 follow-up

Base commit b50581f. This is a source change. Existing installed copies will keep their old behaviour until updated.

## Using the changes

- Choose Ink or Focus on the first page of the welcome guide. Existing choices are preserved. On the phone choose Settings → Design → Ink. In Ink, a ring marks approval and a rounded square marks an error. The header announces status changes. Still, Minimal and reduced motion turn off gaze tracking.
- Use More → Local question for a single typed question. Save an installed Ollama model under Without internet first. Only the model name goes to the local metadata check. A valid local model then receives the question. The client uses 127.0.0.1 port 11434, refuses redirects and remote model metadata and does not fall back to another provider. A trusted Ollama service is required. Clear and close discards the displayed text. The tool does not control Ollama's own logs, the microphone or other running tasks. Ordinary Private chat still allows cloud requests.
- Growth Pulse displays p95 after 20 samples in seven days. Voice time includes endpoint detection through the first useful answer written to the output device. This excludes acknowledgements and does not measure physical speaker delay. Interrupt time is reported separately. Positive ratings count only explicit ratings. Unmeasured task success is unknown.
- Schedule time-sensitive protocols with time_sensitive set to true. Existing schedules can use skip_and_tell. Late calendar-triggered protocols and late starts within ten minutes of a live event for that protocol are skipped. No natural-language deadline is inferred for old routines without those signals.
- Default node pairing now needs a working OS vault. Revoke old pairings in Companion and pair again with the intended hub. Old unscoped vault entries and ~/.jarvis_node_token are ignored and left in place. Remove obsolete copies after revocation. A custom --token-file explicitly opts into plaintext storage. Prefer the vault.
- The node CLI exposes info by default. Add --allow find_file or another named capability only on devices where it is wanted, on each launch. Excerpt access can reveal personal text under Documents, Downloads and Desktop. Recent request IDs are remembered across reconnects within one process, up to 1,024 requests. There is no cross-restart distributed lock.

## Verification and limits

The release workflow already required its test job. The change broadens that job to Ruff, the push suite and slow browser walks. The updater skips 0.12.3, 0.13.0 and 0.13.1 as a precaution. This does not prove those installers were bad or remove releases from GitHub. Installer signing and independent signature verification remain open.

Screen walks use a trusted Python harness, a credential stand-in, disposable browser data and intercepted offline resources. Only candidate CSS is overlaid. This requires trust in the running Jarvis installation, Python dependencies and Chromium. It is not a host-level sandbox. Python patch tests use the existing separate container path. A successful walk cannot authorize installation.

The existing pipeline already separates tool events from generated text, protects pending approvals from the hesitation filter, routes bilingual speech and supports direct reading of dropped files. Hybrid knowledge recall and the separate lexical file search have different coverage. Changing or deleting documents invalidates embeddings. The new write guard also rejects a stale embedding response after an edit.

Remaining engineering includes storage encryption and migration, signed updates, OS sandboxing, per-turn provider receipts, end-to-end device sync, OCR and citation coverage, live partial speech and language parity. Voice fallback still offers replay of an interrupted phrase. No claim of seamless timbre or acoustic echo cancellation on every device.

Before distribution, verify WebView2 and Edge under a fresh Windows profile, headset and speaker interruption latency, Romanian calls, Android background audio, actual Ollama and provider routing, and Google or telephone actions with dedicated test accounts. No live sends or calls are part of the automated checks.
