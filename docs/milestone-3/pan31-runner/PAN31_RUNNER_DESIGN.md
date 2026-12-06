# PAN-31 disposable render-runner design

**Status:** Design and policy prepared; **no runner, VM, container, network boundary, or image has been provisioned.**\
**Provisioning authorization:** Required and not granted.\
**Current candidate execution:** None. The Arena workspace and isolated worktree do not meet PAN-31's dedicated disposable-runner criterion.

The machine-readable policy is [`runner-policy.json`](runner-policy.json). It is deliberately non-runnable as-is: engine version, OCI image digest, candidate runtime binary hashes, and browser digest are unset. Do not interpret this as a validated sandbox or a request to launch it.

## Security boundary

The runner should be a **rootless, disposable OCI container**, one per test/candidate, on an approved host. Use Podman rootless or an equivalently reviewed engine; never `--privileged`, a host Docker/Podman socket, host PID/IPC/network namespaces, or a shared long-lived container. The policy requires:

- Network namespace set to `none`; no DNS, ingress, host gateway, cloud metadata, or proxy. Runtime package installs use a pre-staged read-only dependency store only. No broad egress allowlist is part of this design.
- Read-only root filesystem; non-root UID/GID 65532; all Linux capabilities dropped; `no_new_privileges`; the engine's enforcing seccomp default; AppArmor/SELinux enforcing when available; no devices.
- Only four explicit data mounts: immutable candidate source (`/source`, read-only), lockfile-verified dependencies (`/deps`, read-only), hash-verified rights-cleared fixtures (`/input`, read-only), and a dedicated bounded output directory (`/out`, writable). Do not mount the host home, credentials, project root, source checkout as writable, proc/sys, SSH, cloud config, or container-engine sockets.
- Private PID/IPC/UTS/user namespaces. Do not expose host process state or host services.
- Minimal environment created from empty (`env -i` semantics): only PATH, HOME, TMPDIR, locale, timezone, and explicitly reviewed runtime switches. Never pass secret-like variables, database URLs, API tokens, proxy variables, GitHub variables, or host environment wholesale.

## Resource and temporary-storage limits

Initial limits in `runner-policy.json` are conservative starting values, not runtime-validated sizing:

- 2 CPUs; 4 GiB memory and 4 GiB memory+swap ceiling; 128 PIDs; 512 MiB shared memory.
- 15-minute wall-clock timeout per test job.
- 1 GiB `/tmp` tmpfs (`nodev,nosuid,noexec`) and 2 GiB `/work` tmpfs (`nodev,nosuid`). Candidate builds and browser caches must not spill to host storage.
- `/out` host mount capped at 1 GiB using an actual filesystem/project quota. If the chosen host cannot enforce that quota, stop rather than treating the JSON value as enforcement.
- No GPU, device, or host-cache passthrough. If a candidate needs more resources, record the failing evidence and request a reviewed limit change before provisioning.

## Dependency and code staging

1. Pin each candidate by the existing local source commit and a read-only archive/tree digest. Keep HyperFrames and MakeMyClip in separate runs.
2. Verify candidate lockfile hashes against the static review: HyperFrames `bun.lock` SHA-256 `dace52a2adffa71e374c4ec5c8a2b291fddba02b4c326d3d6a10e6be75d21cdb`; MakeMyClip `pnpm-lock.yaml` SHA-256 `27ea41239059715981e85ec5acd7fbc5e2e3b81cae09b6e60e1d9eef6b5f0457`.
3. Pin runtime binaries exactly and verify their hashes. Candidate minima are HyperFrames Node `>=22.19.0` plus Bun `1.4.4`; MakeMyClip Node `>=24` plus pnpm `12.16.1`. The exact Node patch/build and HyperFrames browser build are intentionally not selected yet.
4. Review install/preinstall/postinstall scripts from the lockfile and package manifests. Do not execute install lifecycle scripts on the host. Build/install only inside the disposable runner with no secrets and no network, from pre-staged dependencies. If offline install is impossible, stop; do not temporarily enable broad network access.
5. Use only synthetic or explicitly rights-cleared fixtures with a source/usage record and exact SHA-256. Do not mount personal media, production database state, user tokens, or provider credentials.
6. Invoke only a narrow adapter command with explicit input/output paths and a timeout. Treat candidate logs, generated metadata, and output as untrusted. Shorts Agent remains responsible for FFprobe, caption, rights, QA, approval, and publication decisions.

## Validation checklist before any candidate code runs

A future operator must capture all of these checks from the provisioned runtime; none has been executed yet:

1. **Identity:** engine/version, rootless status, host runtime identity, immutable image digest, candidate commit/tree hash, lockfile hashes, and fixture hashes match the approved manifest.
2. **Isolation:** container user is non-root; root is read-only; capabilities are empty; seccomp and mandatory access control are enforcing; no host namespace/socket/device/home/credential mount exists.
3. **Secret isolation:** construct a test-only host canary outside all mounts and verify it is absent in the container. Verify the container environment contains no token/secret/database/proxy variables. This is a non-secret sentinel, not a real credential test.
4. **Network denial:** verify no usable non-loopback interface, no DNS, no route to a test endpoint/host gateway, and no cloud metadata route. Any successful egress is a hard failure. Do not test by sending actual credentials or private media.
5. **Resource limits:** inspect the cgroup/engine configuration and verify CPU, memory, swap, PIDs, shared memory, tmpfs, output quota, and wall-clock timeout. Run benign over-limit canaries only after authorization; verify they are terminated without affecting the host.
6. **Artifact boundary:** confirm source/dependency/input mounts are read-only; only `/out` changes; output size stays within quota; FFprobe and M3 QA independently inspect the resulting MP4.
7. **Cleanup:** stop/kill the container, remove it, destroy `/work`, `/tmp`, and per-run dependency/browser caches, verify its runtime ID no longer exists, then retain only reviewed logs/manifests/MP4 evidence in the designated deliverables folder.

## Provisioning gate and open items

The workspace lacks Docker, Podman, Buildah, Nerdctl, Bubblewrap, Firejail, and NsJail. A trivial unprivileged namespace probe previously succeeded only for `/usr/bin/true`; it did not establish a usable disposable security boundary. No engine, image, or network boundary was created by preparing this design.

Still required before PAN-31 can be closed:

- Explicit authorization to create the resource/network boundary and select/provision the host/engine.
- Pin and hash the OCI image, engine, Node/Bun/Python binaries, and (for HyperFrames) Chrome/Puppeteer browser.
- Validate the checklist above with actual, non-sensitive fixtures and record logs/results.
- Run candidate runtime compatibility only after validation; if a boundary or requirement fails, stop and report it rather than running candidates on the workspace host.

Until then, PAN-31 stays unmet, candidate runtime results stay **unverified**, and no M3 merge/deploy/publish is implied.
