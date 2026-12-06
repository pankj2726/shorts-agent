# Reproducible M3 render/test environment

This guide reproduces offline M3 tests and their synthetic FFmpeg render. It is **not** a production deployment guide and does not configure TTS, stock providers, a database service, YouTube, or an approval channel. The recorded work ran in the Arena sandbox and isolated Git worktree, not a separately provisioned disposable VM/container. PAN-31 remains unmet; no runner was provisioned. The prepared policy and checklist are in [`pan31-runner/PAN31_RUNNER_DESIGN.md`](pan31-runner/PAN31_RUNNER_DESIGN.md).

## Tested environment and result records

- Project baseline: `df620f177975e2a0ff0513660d7b6ba3bd81d233`; feature branch: `m3/rendering-integrity-rights`.
- Python: `3.13.18`, x86_64 Linux.
- Python test packages: exact versions in [`environment/requirements-m3-test.lock.txt`](environment/requirements-m3-test.lock.txt). It includes pytest, Pillow, requests, tenacity, and observed transitives; it intentionally excludes provider SDKs. These are version pins, not wheel-hash pins.
- FFmpeg/ffprobe: Debian trixie `7.1.5-0+deb13u1`, extracted rather than installed system-wide. `libx264`, AAC, and `subtitles` are present. The extracted toolchain itself is not bundled in this repository; package names, versions, filenames, and SHA-256 values are in [`evidence/ffmpeg-packages.lock.txt`](evidence/ffmpeg-packages.lock.txt).
- Owner-accepted latest verified **full-suite** checkpoint: **379 passed, 3 skipped**, retained in [`evidence/pytest-clean-venv.log`](evidence/pytest-clean-venv.log). The three skips are one live-PostgreSQL test (no server configured) and two router-matrix cases with no modality constraint.
- Historical workspace log [`evidence/pytest-full.log`](evidence/pytest-full.log) records **389 passed, 3 skipped**. Preserve it as historical, not as the controlling verified count. A prior clean-venv 389 claim has no matching retained raw log. No rerun was undertaken solely to reconcile those older counts; GitHub PR CI later reported 394 passed, 4 skipped on code/CI head `233d821`, separately from the owner-designated 379/3 checkpoint.
- Earlier, after the publisher's same-snapshot upload hardening but before render-input TOCTOU hardening, `pytest -q tests/test_publish_gate.py` passed **36 tests**, a 12-file M3-focused run passed **205 tests, 1 skipped** (including a real synthetic FFmpeg/ffprobe render), and the rights/render subset passed **22 tests**. These results are historical for the render changes; see [`evidence/pytest-publish-gate-post-snapshot.log`](evidence/pytest-publish-gate-post-snapshot.log), [`evidence/pytest-m3-precommit-focused.log`](evidence/pytest-m3-precommit-focused.log), and [`evidence/pytest-rights-evidence-final.log`](evidence/pytest-rights-evidence-final.log).
- Current render-input snapshot/TOCTOU validation: **209 passed, 2 skipped** across 12 M3-related test files, with the new path-replacement regression included. The two skips are the real FFmpeg integration (ffmpeg/ffprobe absent from the current sandbox) and the live PostgreSQL case (no server configured). Raw output: [`evidence/pytest-render-input-snapshot-final.log`](evidence/pytest-render-input-snapshot-final.log). `python3 -m compileall -q agent tests` passed; see [`evidence/compileall-render-input-snapshot-final.log`](evidence/compileall-render-input-snapshot-final.log). No provider, database service, or YouTube call was made during the Arena validation; the full suite was not rerun locally. The separate GitHub PR CI result is noted above.

## Re-run offline tests

From a clone of this repository, use a clean Python environment and a locally extracted FFmpeg build verified against the lock file. The package lock pins versions but has no wheel hashes; `pip install -r` may contact the configured package index. For a network-denied runner, stage and review the pinned wheels first, then install with `pip install --no-index --find-links "$WHEELHOUSE" -r ...`. Do not relax the runner's network policy to install dependencies.

```bash
REPO="$(git rev-parse --show-toplevel)"
cd "$REPO"

python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install -r "$REPO/docs/milestone-3/environment/requirements-m3-test.lock.txt"

# Set TOOLCHAIN to your locally extracted, hash-verified Debian FFmpeg runtime.
export TOOLCHAIN="/path/to/verified/toolchain"
export PATH="$TOOLCHAIN/bin:$PATH"
command -v ffmpeg
command -v ffprobe
ffmpeg -hide_banner -version | head -n 1
ffprobe -hide_banner -version | head -n 1

# Keep generated render artifacts outside the tracked evidence directory.
RUN_DIR="$(mktemp -d)"
export SHORTS_TEST_ARTIFACT_DIR="$RUN_DIR/evidence"
python -m compileall -q agent tests
pytest -q -rs
```

Check that `ffmpeg` and `ffprobe` resolve to the verified toolchain and include `libx264`, AAC, and the `subtitles` filter; the integration test has a skip marker if either binary is absent. A future full-suite run may produce a different count; do not rewrite the retained 379/3 or historical 389/3 logs to match it. The post-hardening focused pre-commit slice used these 12 test files (its only skip is the unconfigured live-PostgreSQL case):

```bash
pytest -q -rs \
  tests/test_assets_download.py tests/test_captions.py tests/test_comment_write_gate.py \
  tests/test_db.py tests/test_legacy_phase3_entrypoint.py tests/test_pipeline_guard.py \
  tests/test_publish_gate.py tests/test_render_approval_gate.py tests/test_render_contract.py \
  tests/test_render_integration.py tests/test_rights.py tests/test_telegram_guard.py
```

To run only the real synthetic render test:

```bash
pytest -q -s tests/test_render_integration.py
```

## Rebuild the extracted Debian FFmpeg runtime

The previous wrappers were workspace-path-specific and are not included. The repository includes the Debian package lock but not extracted binaries or downloaded `.deb` files. On a trusted Debian x86_64 trixie environment, use an authenticated/signed Debian package source and verify every package hash before extraction. Do not substitute a different build or update the lock silently.

```bash
REPO="$(git rev-parse --show-toplevel)"
: "${TOOLCHAIN:?Set TOOLCHAIN to a dedicated local extraction directory}"
LOCK="$REPO/docs/milestone-3/evidence/ffmpeg-packages.lock.txt"
DEBS="$TOOLCHAIN/debs"
mkdir -p "$DEBS" "$TOOLCHAIN/root" "$TOOLCHAIN/bin"

awk -F '\t' 'NF == 4 && $1 !~ /^#/ { sub(/^Package: /, "", $1); sub(/^Version: /, "", $2); print $1 "=" $2 }' "$LOCK" \
  | while IFS= read -r package_version; do (cd "$DEBS" && apt-get download "$package_version"); done

awk -F '\t' 'NF == 4 && $1 !~ /^#/ { print $4 "  " $3 }' "$LOCK" > "$DEBS/SHA256SUMS"
(cd "$DEBS" && sha256sum -c SHA256SUMS)
for package in "$DEBS"/*.deb; do dpkg-deb -x "$package" "$TOOLCHAIN/root"; done
```

Create relocatable wrappers so the extracted libraries are found without modifying the host:

```bash
for program in ffmpeg ffprobe; do
  cat > "$TOOLCHAIN/bin/$program" <<'SH'
#!/bin/sh
HERE=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export LD_LIBRARY_PATH="$HERE/root/usr/lib/x86_64-linux-gnu:$HERE/root/usr/lib/x86_64-linux-gnu/pulseaudio:$HERE/root/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$HERE/root/usr/bin/$(basename -- "$0")" "$@"
SH
  chmod +x "$TOOLCHAIN/bin/$program"
done
```

Then add `$TOOLCHAIN/bin` to `PATH` and verify the version and required encoder/filter entries. Keep the extraction outside the repository and do not add host credentials, production files, or API keys to the test environment.

## Scope and safety limits

- The real render is a synthetic sine-wave tone plus deterministic scene cards and test captions. It does not call `agent.main` or use a real voice, stock clip, music track, or personal asset.
- The regular pipeline remains gated on owner-approved rights evidence and an approval channel. Production TTS, stock, music, comment-data inference, upload, and scheduling are out of scope.
- Caption QA samples three cue frames. It is not OCR, full safe-area/readability review, or human approval.
- The retained synthetic MP4/ffprobe/QA-v1 artifacts predate render-input snapshots and are historical evidence only. A current-code real FFmpeg render is still required to validate snapshot hardening end-to-end with the pinned toolchain.
- Do not use these commands to publish, schedule, or upload. No such action is part of M3 validation.
