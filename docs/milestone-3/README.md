# Milestone 3 — rendering integrity and rights controls

**Status: M3 branch pushed; Draft PR [#14](https://github.com/pankj2726/shorts-agent/pull/14) is open against `main`. It remains unmerged, undeployed, unpublished, and unscheduled.**\
**Baseline:** `df620f177975e2a0ff0513660d7b6ba3bd81d233`\
**Documentation:** `docs/milestone-3/` in this repository\
**Branch:** `m3/rendering-integrity-rights`

M3 hardens the Shorts Agent's storyboard-to-pixels contract, media validation, caption burn-in, hash-bound asset-rights checks, and approval/publish gates. The suite has exercised a real, local FFmpeg render from synthetic fixtures. It has **not** exercised the production pipeline, live TTS/stock providers, a managed database, or YouTube. The route audit also closed accidental Telegram polling/remote-control and scheduled comment-write paths, and retired the stale Phase 3 entry point; no external side effect was performed.

## What changed

- Added a versioned `shorts-render-v1` contract. Storyboard start times become 30-fps frame boundaries; scene `visual`, `search_keyword`, and timing labels are painted into deterministic scene cards or stock overlays.
- Made deterministic cards the explicit default. Stock mode is opt-in, requires a complete one-to-one scene mapping, and does not silently fall back to cards or generated media.
- Removed Pollinations/procedural stock substitutions and the implicit `pyttsx3` fallback. Provider failure is fatal; the provider and voice are surfaced as TTS metadata.
- Validated caption timing against probed audio; missing captions or unknown audio duration fail closed. ASS text is escaped and kinetic chunks reset across long pauses.
- Added independent `ffprobe` output checks, loudness measurement, decoded caption-band pixel sampling, a hashed scene plan, and a hash-bound rights snapshot.
- Added a strict rights-record format with SHA-256-bound subjects and evidence. Render checks require verified `render` permission; publish checks additionally require `platform_upload`, `public_distribution`, commercial-or-both usage, and no unhandled required attribution.
- Persisted QA JSON, output SHA-256, and contract version; approval rows bind both the exact MP4 hash and the rights-snapshot SHA-256. At upload, the publisher hashes a private temporary snapshot and streams from that same open handle, preventing a later pathname replacement from changing the uploaded bytes. Grant and publish recheck the attested file, manifest digest, and current rights evidence.
- Closed the render-input TOCTOU: voice audio, captions, font, scene media, and optional music are copied into a private render directory and hashed before rights checks. Rights validation and renderer/QA inputs now use those same snapshots; QA v2 validates the path-free hash manifest against the rights snapshot and caption-text digest. The offline regression replaces every source path after rights verification and confirms the approved snapshot bytes still reach the renderer and QA.
- Added additive SQLite and PostgreSQL schema changes. SQLite migration is exercised locally; PostgreSQL DDL is checked statically only.
- Disabled all Telegram polling/callback acknowledgement and turned the `/status`/`/pause`/`/resume` command handler into a no-op; removed the Telegram command workflow schedule and secret injection. Kept comment replies/moderation draft-only behind a code-level closed gate, and retired the scheduled comment workflow. Replaced the obsolete direct Phase 3 script with an inert refusal stub so it cannot call providers or write QA state outside the current gates.

## Validation and handoff count

- The owner-designated latest verified **full-suite** checkpoint remains **379 passed, 3 skipped**; raw log: [`evidence/pytest-clean-venv.log`](evidence/pytest-clean-venv.log). The historical workspace run of **389 passed, 3 skipped** is preserved separately at [`evidence/pytest-full.log`](evidence/pytest-full.log), is not controlling, and was not rerun solely to reconcile counts. The prior PAN-42 comment citing 389 for both environments remains stale.
- GitHub PR CI on code/CI head `233d821` (run [47700020277](https://github.com/pankj2726/shorts-agent/actions/runs/47700020277)): **394 passed, 4 skipped**; critical/full Ruff lint, preflight, and high-severity Bandit passed. Skips: live PostgreSQL, real FFmpeg/ffprobe render, and two router cases without modality constraints. This PR CI result is distinct from the owner-accepted 379/3 checkpoint and historical 389/3 workspace result.
- Latest current-code M3-focused validation: **209 passed, 2 skipped** across 12 files, including the new source-replacement TOCTOU regression; raw log: [`evidence/pytest-render-input-snapshot-final.log`](evidence/pytest-render-input-snapshot-final.log). One skip is the real FFmpeg integration because ffmpeg/ffprobe are not installed in this current sandbox; the other is the live-PostgreSQL test. No real render was rerun after snapshot hardening.
- `python3 -m compileall -q agent tests` passed after the snapshot changes; raw log: [`evidence/compileall-render-input-snapshot-final.log`](evidence/compileall-render-input-snapshot-final.log). No full-suite rerun was performed locally; GitHub PR CI is recorded above.
- Earlier evidence remains historical: the upload-gate test passed 36 tests, the pre-snapshot 12-file M3 slice passed 205/1 (including a real synthetic FFmpeg render), and the rights/render subset passed 22. These logs predate the render-input TOCTOU fix and do not validate the current render implementation.
- The retained synthetic 15-second sample is 1080×1920 H.264/AAC at 30 fps (450 frames), −13.97 LUFS; three caption frames passed a pixel-presence check, not OCR. Its saved QA JSON is **QA v1, pre-snapshot evidence** and is not accepted by the current QA-v2 publish gate. No current-code real-render artifact is claimed.
- The owner-accepted count, historical count, current focused result, and artifact hashes are recorded in [`evidence/m3-environment-manifest.json`](evidence/m3-environment-manifest.json). No provider or production service was contacted.

## Linear evidence (comments only)

Evidence comments were posted to the existing M2 follow-ups; all remain open/Backlog and no new Linear project or issue was created:

- [PAN-31 — reproducible render environment](https://linear.app/panx0306/issue/PAN-31/m2-pin-a-reproducible-media-render-test-environment#comment-8452dc81) · [runner-boundary clarification](https://linear.app/panx0306/issue/PAN-31/m2-pin-a-reproducible-media-render-test-environment#comment-2d4ae6f4)
- [PAN-39 — rights records/gate](https://linear.app/panx0306/issue/PAN-39/m2-follow-up-add-provenance-backed-asset-rights-records-and-a-fail#comment-92b93f6f)
- [PAN-42 — independent render QA](https://linear.app/panx0306/issue/PAN-42/m2-follow-up-probe-encoded-mp4-metadata-and-validate-visible-captions#comment-b9e7b483)

## Evidence and guides

- [Validation report](M3_VALIDATION_REPORT.md)
- [Reproducible environment guide](REPRODUCIBLE_ENVIRONMENT.md)
- [Owner-decision handoff report](OWNER_DECISION_REPORT.md)
- [Decision and risk register](DECISIONS_AND_RISKS.md)
- [External side-effect / approval-route audit](EXTERNAL_SIDE_EFFECT_AUDIT.md)
- [Static renderer-candidate review](CANDIDATE_RENDERER_REVIEW.md)
- [PAN-31 runner design (not provisioned)](pan31-runner/PAN31_RUNNER_DESIGN.md)
- [M3 rendering architecture diagram](M3_RENDERING_ARCHITECTURE.svg)
- [Synthetic MP4](evidence/m3-synthetic-scene-card-test.mp4)
- [Independent QA report](evidence/m3-synthetic-scene-card-test.qa.json)
- [Independent ffprobe JSON](evidence/m3-synthetic-scene-card-test.ffprobe.json)
- [Middle-cue decoded frame](evidence/m3-synthetic-caption-frame.png)
- [Environment manifest](evidence/m3-environment-manifest.json)
- [Owner-accepted 379-test log](evidence/pytest-clean-venv.log)
- [Historical 389-test workspace log](evidence/pytest-full.log)
- [Post-hardening publisher-gate test log](evidence/pytest-publish-gate-post-snapshot.log)
- [M3-focused post-hardening pre-commit test log](evidence/pytest-m3-precommit-focused.log)
- [Current render-input snapshot / TOCTOU-focused M3 test log](evidence/pytest-render-input-snapshot-final.log)
- [Current render-input snapshot compileall log](evidence/compileall-render-input-snapshot-final.log)
- [Earlier rights/render tests with byte-identical copyright evidence](evidence/pytest-rights-evidence-final.log)
- [Earlier publisher-snapshot compileall log](evidence/compileall-after-snapshot.log)
- [Pinned clean-venv compile log (historical)](evidence/compileall-clean-venv.log)
- [Evidence checksum manifest](evidence/SHA256SUMS.txt)
- [Python test package pins](environment/requirements-m3-test.lock.txt)
- [FFmpeg Debian package lock and hashes](evidence/ffmpeg-packages.lock.txt)

## Still blocked / deliberately not done

The regular pipeline remains blocked by default because no approval channel is registered. Production TTS/voice, stock footage, and music still lack exact-hash rights evidence; rights policy, monetization scope, attribution handling, and human review remain open. See the decision register. Tests ran in the tool's sandboxed workspace, not a separately provisioned disposable VM/container. **Agent decision: treat PAN-31's literal dedicated-runner criterion as unmet; require a separately provisioned disposable runner before claiming it is satisfied.** A resource-limited, network-disabled OCI runner policy and validation procedure are prepared in `docs/milestone-3/pan31-runner/`, but the image digest is unset and no runner was provisioned pending explicit resource/network-boundary authorization.

No secrets, personal media, provider APIs, cloud databases, YouTube upload, comment, moderation, scheduling, or candidate runtime was used. The optional manual smoke workflow remains unrun and requires explicit provider-call authorization. Do not mark M3 complete or merge/deploy/publish this branch while the open decisions and review gates remain unresolved.
