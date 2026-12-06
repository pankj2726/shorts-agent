# M3 validation report

**Run date:** 2026-12-06 (Asia/Kolkata)\
**Source baseline:** `df620f177975e2a0ff0513660d7b6ba3bd81d233`\
**Work branch:** `m3/rendering-integrity-rights`\
**State:** render-input TOCTOU fix and focused offline regression are implemented and pass. The feature branch is pushed and Draft PR [#14](https://github.com/pankj2726/shorts-agent/pull/14) is open against `main`; no merge, deployment, publication, or schedule occurred. Current CI checks are tracked on the PR.

> **Historical report / count discrepancy:** This document preserves the prior 389-test report. For the current owner handoff, treat **379 passed, 3 skipped** as the latest verified full-suite checkpoint, per owner direction. The retained `pytest-clean-venv.log` records 379; `pytest-full.log` records a later workspace run of 389 and is retained as historical, not as the controlling verified count. A prior PAN-42 Linear comment claimed 389 for both environments; it predates the owner correction and remains uncorrected, and no matching raw clean-venv 389 log is retained. Treat that comment as stale. No full suite was rerun solely to reconcile these records; the separate PR CI run below does not replace the 379/3 owner checkpoint or the historical 389/3 log. The latest current-code focused M3 slice is **209 passed, 2 skipped**; it includes the render-input snapshot regression and does not reconcile or replace the full-suite checkpoint. Earlier 36/205/22 focused logs predate render-input snapshot hardening. See [`OWNER_DECISION_REPORT.md`](OWNER_DECISION_REPORT.md).

## Test results

| Check | Result |
|---|---|
| `python3 -m compileall -q agent tests` | Passed after render-input snapshot hardening; current raw result: [`evidence/compileall-render-input-snapshot-final.log`](evidence/compileall-render-input-snapshot-final.log) |
| Current M3-focused test slice | **209 passed, 2 skipped** across 12 M3-related files, including source-replacement, stale-QA-version, and rights-manifest mismatch regressions; raw output: [`evidence/pytest-render-input-snapshot-final.log`](evidence/pytest-render-input-snapshot-final.log). The skips are the real FFmpeg/ffprobe integration (toolchain absent in the current sandbox) and live PostgreSQL (not configured). |
| Follow-up CI-lint regression subset | **70 passed, 1 skipped** across `test_rights.py`, `test_render_contract.py`, `test_render_integration.py`, and `test_publish_gate.py` after fixing the CI-reported import-order and open-file findings. The real FFmpeg/ffprobe integration skipped because the toolchain is absent. |
| Owner-accepted latest verified full-suite checkpoint | **379 passed, 3 skipped**; raw retained log: [`evidence/pytest-clean-venv.log`](evidence/pytest-clean-venv.log). This checkpoint predates the final publisher snapshot change. |
| GitHub PR CI (run [47700020277](https://github.com/pankj2726/shorts-agent/actions/runs/47700020277), code/CI head `233d821`) | **394 passed, 4 skipped**; critical/full Ruff lint, preflight, and high-severity Bandit passed. Skips: live PostgreSQL, real FFmpeg/ffprobe integration, and two router cases without modality constraints. This distinct PR CI count does not replace or reconcile the owner 379/3 checkpoint or historical workspace 389/3 result. |
| Post-hardening focused publisher validation | **36 passed** in `pytest -q tests/test_publish_gate.py`, including a regression that replaces the source path after approval verification and confirms the hashed snapshot bytes are what the uploader receives; raw output: [`evidence/pytest-publish-gate-post-snapshot.log`](evidence/pytest-publish-gate-post-snapshot.log). |
| Earlier pre-render-snapshot M3 validation | **205 passed, 1 skipped** across 12 files; included real synthetic FFmpeg/ffprobe integration and publisher source-path replacement. Historical only; it does not validate the current render-input snapshot fix. Raw output: [`evidence/pytest-m3-precommit-focused.log`](evidence/pytest-m3-precommit-focused.log). |
| Earlier rights/render regression with byte-identical copyright evidence | **22 passed** across `tests/test_rights.py` and `tests/test_render_integration.py`, including a real synthetic render; predates render-input snapshot hardening. Raw output: [`evidence/pytest-rights-evidence-final.log`](evidence/pytest-rights-evidence-final.log). |
| Historical workspace report/run | **389 passed, 3 skipped**; raw workspace log: [`evidence/pytest-full.log`](evidence/pytest-full.log). Preserved, but not the controlling verified count for this handoff. |
| Historical clean-venv 389 claim | A prior report claimed 389, but the retained clean-venv log records 379; no matching raw 389 clean-venv log is retained. |
| Render-input snapshot integrity | Voice audio, caption VTT, font, scene files, and optional music are copied to a private temporary tree and hashed before rights checks. Rendering and rights checks consume the same copies; caption QA consumes immutable text. QA v2 verifies the input manifest against the rights snapshot and caption digest; QA v1 attestations are refused by current publish checks. Regression replaces every source path after rights verification and passed in the current focused run. |
| Approval/rights-manifest binding | Approval rows persist the exact rights-snapshot SHA-256; grant and publish reject missing or changed manifest digests. The publisher hashes a private snapshot and uploads from the same open handle, preventing path replacement between verification and read. Legacy SQLite approval rows migrate with a null digest and remain unusable until a new approval is granted. |
| Real-render integration | Retained synthetic FFmpeg/ffprobe evidence was generated before render-input snapshot hardening under QA v1. The current sandbox has no ffmpeg/ffprobe binaries, so the real-render case skipped during the latest 209/2 focused run; no current-code v2 real render is claimed. |
| `git diff --check` | Pass after final M3 repository code/workflow edits; evidence checksums are refreshed after the current validation logs |
| Side-effect/approval-route audit | Static route inventory plus regression tests; Telegram command, polling, and callback paths are inert; comment writes/moderation remain draft-only; stale Phase 3 entry point exits before side effects |
| Candidate renderer review | HyperFrames and MakeMyClip reviewed statically only; no candidate dependency or code executed |

Skip notes:

- In the latest current-code focused slice, `tests/test_db.py::test_ensure_schema_against_a_live_server` skipped because no live PostgreSQL server is configured, and `test_real_render_ffprobe_and_visible_caption_qa` skipped because ffmpeg/ffprobe are absent from the current sandbox. SQLite migration tests ran; PostgreSQL DDL was checked statically. The historical synthetic FFmpeg evidence was not regenerated after snapshot hardening.
- In the owner-accepted full-suite checkpoint, one live-PostgreSQL test and two parameter cases in `tests/test_router_matrix.py::test_task_without_modality_constraint_is_not_filtered` skipped; those router cases intentionally skip tasks that impose no modality constraint.

The offline test environment initially lacked `tenacity`, although it is already declared in the project's `requirements.txt`. `tenacity==9.2.1` was installed into the ephemeral test environment, then the full suite passed. See the exact tested package pins in [`environment/requirements-m3-test.lock.txt`](environment/requirements-m3-test.lock.txt); provider SDKs were not installed.

## Approval, external-side-effect, and candidate audit

- Static search found the sole YouTube `videos().insert` path in `agent/modules/publish.py`; its first action is verification of the exact MP4 hash plus a persisted QA report and rights-snapshot hash. The only approval grant entry point is `scripts/approve_video.py`; no `agent/` module grants its own approval. No live approval, upload, schedule, or database change occurred.
- Telegram outbound, inbound polling, and callback acknowledgement now refuse network requests. The command handler is inert; its workflow is manual-only, unscheduled, and receives no secrets.
- Review found an old scheduled comment workflow that could send model-generated replies/moderation after a 14-day draft period. The workflow is now manual-only without secrets; public replies/moderation are draft-only behind a code-level false gate, and direct caller `draft_mode=False` does not bypass the guard. No comments were read, sent, or moderated.
- The legacy `scripts/generate_phase3.py` bypassed the current render/attestation path and attempted direct provider calls. It now exits before importing project code or creating files; a subprocess regression test passes token-like dummy environment values and verifies no token echo or output files.
- The scheduled daily pipeline remains untriggered; by default its approval preflight stops before expensive provider/render stages. `APPROVAL_REQUIRED=false` can still initiate provider-dependent generation but cannot bypass `upload_short()`'s persisted approval check. Do not set it or trigger a provider workflow without explicit owner authorization. The manual smoke workflow also remains unrun and requires provider-call authorization.
- Candidate checkouts HyperFrames (`1fc9d60cd00bfe33f15e2b1b48d27ed937de78de`, Apache-2.0) and MakeMyClip (`285876bdf8f98f7042201c271362476a91713bae`, MIT; package says `0.0.0-development`) received static-only compatibility/dependency/source inspection. No candidate code, skill, or lifecycle script ran; compatibility and runtime security remain unverified. Full notes: [`CANDIDATE_RENDERER_REVIEW.md`](CANDIDATE_RENDERER_REVIEW.md).
- PAN-31 runner policy, limits, secret isolation, teardown, and validation checklist are prepared at [`pan31-runner/PAN31_RUNNER_DESIGN.md`](pan31-runner/PAN31_RUNNER_DESIGN.md). The image digest and engine version are unset; no runner/network boundary was provisioned. This does not satisfy PAN-31.
- Full route table and residuals: [`EXTERNAL_SIDE_EFFECT_AUDIT.md`](EXTERNAL_SIDE_EFFECT_AUDIT.md).

## Actual render evidence

The test `tests/test_render_integration.py::test_real_render_ffprobe_and_visible_caption_qa` previously rendered a synthetic sine-wave voice fixture and three synthetic storyboard cards. It made no TTS, stock, music, model, cloud, or publishing request. These retained artifacts predate render-input snapshot hardening, and the QA JSON records `shorts-render-qa-v1`; current QA v2 deliberately rejects v1 persisted attestations. The current sandbox lacks ffmpeg/ffprobe, so this real-render test was skipped after the latest hardening. The artifact is retained as historical engineering evidence only at [`evidence/m3-synthetic-scene-card-test.mp4`](evidence/m3-synthetic-scene-card-test.mp4).

Independent probe/QA facts:

- MP4, H.264 video (`yuv420p`), AAC audio, 1080×1920, 30/1 average and nominal frame rate.
- 450 video frames; video/audio/container duration 15.0 seconds.
- 48 kHz, stereo, one audio stream; measured loudness −13.97 LUFS (target −14 ±2 LUFS).
- Three caption cues were sampled at 2.0, 8.0, and 13.0 seconds. All had visible bright pixels in the configured caption ROI. The metric is pixel presence only (`ocr: false`); it does not verify spelling, semantic correctness, readability at device size, or full-frame safe-area compliance.
- The sample frame at 8.0 seconds is [`evidence/m3-synthetic-caption-frame.png`](evidence/m3-synthetic-caption-frame.png). It shows the middle cue alone after a regression fix that prevents kinetic caption chunks spanning long pauses.
- QA report: [`evidence/m3-synthetic-scene-card-test.qa.json`](evidence/m3-synthetic-scene-card-test.qa.json). Independent probe: [`evidence/m3-synthetic-scene-card-test.ffprobe.json`](evidence/m3-synthetic-scene-card-test.ffprobe.json).

| Artifact | SHA-256 |
|---|---|
| MP4 | `5ade23214430eddc8327437f5e6e0df2554d0de95fba3eb32625273e203b774e` |
| QA JSON (repository-relative artifact path; source rights fixture digests) | `d6e8d09fddf55e785f58af88ecc7cb4d6b8276f08f9121ea7505725d245fcc4d` |
| ffprobe JSON | `ff042a51c16d3e042047f5be585aaace87f978cda21114fe05d625bf3bb13cd8` |
| 8-second caption frame | `691a8f3b6dc6cf00cefd6e2833cc512c05ecb771ad3fb5c7d8f061272024a18c` |

## Toolchain facts

- Python `3.13.18`, x86_64 Linux.
- Earlier synthetic render evidence used extracted Debian trixie FFmpeg/ffprobe `7.1.5-0+deb13u1`; workspace-local wrappers set `LD_LIBRARY_PATH` for that extracted runtime. The extracted binaries and wrappers are not bundled in this repository. For the latest render-input hardening tests, neither `ffmpeg` nor `ffprobe` was available on `PATH`, so the current-code real-render case was skipped.
- Verified `libx264`, AAC, and the `subtitles` filter are available.
- The exact 95-package Debian set, filenames, versions, and SHA-256 values are in [`evidence/ffmpeg-packages.lock.txt`](evidence/ffmpeg-packages.lock.txt). The manifest records binary/wrapper hashes and Python versions.
- Tests ran in the tool's sandboxed workspace and isolated Git worktree, not a separately provisioned disposable VM/container. Agent decision: treat PAN-31's literal disposable-runner criterion as unmet and require a separate runner before claiming it is satisfied. None was provisioned pending explicit resource/network-boundary authorization.

## What this does not prove

- The test does not run `agent.main` end-to-end. The normal pipeline preflight has no configured delivery/approval channel, and production TTS, stock, and optional music remain blocked unless exact-hash rights evidence exists.
- The synthetic test tone/card fixture is not a real voice, stock clip, music track, or user asset. Temporary test rights records exist only inside pytest's temporary directory.
- The bundled DejaVu font has SHA-256 `a4c5bc453ca281d90ea079e596da7ae0dfeb5777497c29ec254e76d97ff6f890`; the included Debian copyright evidence has SHA-256 `63d3ba759d12804c5b31a9d5940d855c1820d1f5999e6b0872eb1c7ff045fbc9`. This is technical provenance/license evidence, not legal advice or owner-wide rights approval.
- No live PostgreSQL migration, Supabase write, API/provider request, real media download, human approval, YouTube upload, or scheduling was performed.
- Pixel QA samples only three cue frames and is not OCR. Human content, accessibility, rights, and visual review remain required.

The historical 389-test workspace output and machine-readable count-discrepancy manifest are in [`evidence/pytest-full.log`](evidence/pytest-full.log) and [`evidence/m3-environment-manifest.json`](evidence/m3-environment-manifest.json). The owner-accepted 379-test raw log is [`evidence/pytest-clean-venv.log`](evidence/pytest-clean-venv.log). Verify retained evidence with [`evidence/SHA256SUMS.txt`](evidence/SHA256SUMS.txt). M3 remains open pending the decisions in [`DECISIONS_AND_RISKS.md`](DECISIONS_AND_RISKS.md) and [`OWNER_DECISION_REPORT.md`](OWNER_DECISION_REPORT.md).
