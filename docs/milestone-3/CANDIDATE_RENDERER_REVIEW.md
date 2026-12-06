# Renderer candidate review — static only

**Review date:** 2026-12-06 (Asia/Kolkata)\
**Scope:** MakeMyClip Editor and HyperFrames source checkouts already present in the M2 review sandbox.\
**Runtime result:** NOT TESTED. No candidate code ran, no dependencies were installed, and no credentials or provider APIs were used. PAN-31's separate disposable-runner criterion remains unmet.

## Summary decision

**Keep the current Python/FFmpeg renderer as the only active backend. Do not integrate either candidate yet.** M3's renderer already turns storyboard timing into a deterministic 30-fps scene plan, checks exact-hash media rights before use, burns captions, and feeds an independent ffprobe/caption-pixel/rights QA gate. Neither candidate has passed runtime compatibility or security validation in a disposable runner. A renderer may eventually be placed behind an adapter that returns an MP4 and evidence; the agent's rights, QA, approval, and publishing code must remain authoritative.

| Candidate | Static fit | Runtime / access | Decision |
|---|---|---|---|
| HyperFrames | Strongest visual-composition potential: HTML/CSS/JS and seekable animations can represent timed storyboard scenes and captions. It is a much larger browser-based build with remote-asset, telemetry, provider, and cloud paths to constrain. | Source checkout available; no login or API credentials supplied/used. Requires Node.js >=22.19, Bun 1.4.4, Puppeteer/Chrome, FFmpeg, and its locked workspace dependencies. This environment has Node 20.20.2 and no Bun or container engine. No install/render/test performed. | Defer. Revisit only inside PAN-31 after a minimal local-only adapter and network/telemetry policy are defined and runtime-tested. |
| MakeMyClip Editor | Useful timeline editor for existing footage, silence removal, captions, and FFmpeg export. Its timeline contract is not the Shorts Agent's storyboard/scene plan; an adapter would need to synthesize timeline operations and preserve each scene boundary. | Source checkout available; no login or API credentials supplied/used. Package requires Node >=24 and pnpm 12.16.1; it uses `ffmpeg-static` (the source notes that its binary can be fetched during install) and optional local whisper.cpp/model. Environment has Node 20.20.2 and no pnpm. No install/render/test performed. | Defer. It may be useful later for source-footage editing, not as a drop-in storyboard renderer. |

## MakeMyClip Editor

- **Source:** `https://github.com/MakeMyClip/editor`, source checkout outside this repository at commit `285876bdf8f98f7042201c271362476a91713bae`; the checkout was clean at review. Its remote and HEAD were read locally; this was not a runtime test.
- **Version/license:** `package.json` reports `0.0.0-development`; README text describes release `0.6.0`, so the checkout's package version and README release label do not agree. Top-level license is MIT. This is a top-level license inspection, not a transitive-license audit.
- **Dependency/runtime evidence:** `packageManager` is `pnpm@12.16.1`; Node engine is `>=24`. Direct dependencies include MCP SDK, Hono, `execa`, `ffmpeg-static`, Zod, and a local UI. `pnpm-lock.yaml` SHA-256: `27ea41239059715981e85ec5acd7fbc5e2e3b81cae09b6e60e1d9eef6b5f0457`; `package.json` SHA-256: `0d38272e1b26801ccd5b78905a37a9453e5a3f46711331b15fae89553face442`.
- **Static safety observations:** Its workspace resolver canonicalizes paths and rejects symlink escapes; it documents a residual open-time TOCTOU race. FFmpeg is launched as a child process. The MCP/UI boundaries, all mutating tools, and every path remain subject to a full audit before use. The scanned source showed relative browser `fetch()` calls to the local UI API but no observed third-party API client call; the README's “offline/no telemetry/no API key” claims were not dynamically verified. `ffmpeg-static` is especially relevant because its install path can retrieve a binary; it must not be installed on the host or with ambient credentials.
- **Contract fit:** Timeline operations can represent trims, overlays, audio, captions, and exports. There is no verified direct input contract for the Shorts Agent's `scene_list`, one-to-one scene map, rights snapshot, or M3 QA attestation. Its result cannot be treated as approval or rights evidence.

## HyperFrames

- **Source:** `https://github.com/heygen-com/hyperframes`, source checkout outside this repository at commit `1fc9d60cd00bfe33f15e2b1b48d27ed937de78de`; checkout was clean at review. The source describes the project as a HeyGen-maintained open-source framework/editor.
- **Version/license:** CLI, producer, and engine package manifests report `0.10.15`; top-level README and `LICENSE` identify Apache-2.0. This is a top-level license inspection, not a transitive-license audit.
- **Dependency/runtime evidence:** Root engine is Bun `1.4.4`; CLI/producer/engine require Node `>=22.19.0`. CLI and producer depend on Puppeteer/Chrome; rendering uses a browser/FFmpeg pipeline. The project also contains Docker, cloud, AWS Lambda, GCP Cloud Run, share, Studio, audio, and provider-related functionality. `bun.lock` SHA-256: `dace52a2adffa71e374c4ec5c8a2b291fddba02b4c326d3d6a10e6be75d21cdb`; root `package.json` SHA-256: `0501911535c2bd301318f940ceffb4dc3394a9bb9175d0da51fc337542051dc7`.
- **Static safety observations:** `packages/cli/src/commands/render.ts` imports render telemetry/event helpers and has a Docker option. Producer/engine source contains remote-asset localization/fetch logic; the source tree has provider/cloud features and remote media paths. The candidate must be invoked with an allowlisted environment, no user/provider credentials, network disabled, no host home/socket mounts, and only read-only inputs plus a bounded output mount. We did not establish telemetry behavior, network isolation, or renderer security at runtime. A Docker option in the CLI is not proof that PAN-31 is satisfied.
- **Contract fit:** HTML/CSS/JS and seekable animation can express the storyboard and animated captions. A narrow adapter is plausible, but exact scene boundaries, offline resource closure, dimensions/fps/audio profile, all captions, resource limits, and reproducible output still need tests. Its generated MP4 must be independently re-probed and QA-attested by Shorts Agent; it cannot control rights, approval, or publishing.

## Candidate execution boundary and next gate

Candidate source remains under the separate M2 worktrees. No `npm`, `pnpm`, `bun`, package lifecycle, candidate CLI, renderer, skill, or external provider was run. The environment's Node is `20.20.2`; `bun`, `pnpm`, and host `ffmpeg`/`ffprobe` are absent from PATH (M3 FFmpeg exists only as an extracted local toolchain). The checkout lockfiles were read and hashed, not installed.

Before any dynamic candidate test, use the prepared PAN-31 runner design at [`pan31-runner/PAN31_RUNNER_DESIGN.md`](pan31-runner/PAN31_RUNNER_DESIGN.md). Its OCI image digest and runner identity are intentionally unset because no runner was provisioned. Explicit authorization is still required to create the resource/network boundary. Until then, compatibility and security remain **unverified**, not passed.

## Integration boundary if a candidate is later approved

1. Stage rights-reviewed input files and exact SHA-256 provenance before invoking the adapter.
2. Run the renderer in an isolated disposable runtime with a scrubbed environment and no credentials; deny network by default.
3. Treat renderer output, metadata, and logs as untrusted data. The adapter may return only the output path, declared tool/version, input/output digests, and logs/artifacts.
4. Independently inspect the exact MP4 with the existing FFprobe/QA path, recheck captions and rights, and persist the M3 attestation.
5. Require a human approval row binding exact MP4 SHA-256 **and** rights-manifest SHA-256. The adapter never gets permission to grant approval, alter rights, or call YouTube.
