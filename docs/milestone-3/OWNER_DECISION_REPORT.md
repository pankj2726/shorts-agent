# M3 owner-decision report

**Purpose:** Consolidated decision queue for the owner; recommendations are not approvals.\
**Status:** All listed decisions remain open. No choice, permission, budget, or legal clearance is inferred.\
**Source register:** [`DECISIONS_AND_RISKS.md`](DECISIONS_AND_RISKS.md)\
**Prepared:** 2026-12-06

## Handoff baseline and constraints

- The owner-designated latest verified **full-suite** checkpoint remains **379 passed, 3 skipped**. The historical workspace 389/3 log remains separate and non-controlling. A subsequent GitHub PR CI run on code/CI head `233d821` reported **394 passed, 4 skipped**; that separate CI result does not replace or reconcile the owner-designated checkpoint. No rerun was undertaken solely to reconcile the older counts. After the render-input snapshot/TOCTOU fix, the current 12-file M3-focused slice passed **209 tests with 2 skips**; the source-replacement regression is included. The skips are the real FFmpeg integration because ffmpeg/ffprobe are absent in the current sandbox and the live-PostgreSQL case because no server is configured. See [`evidence/pytest-render-input-snapshot-final.log`](evidence/pytest-render-input-snapshot-final.log). `python3 -m compileall -q agent tests` passed; see [`evidence/compileall-render-input-snapshot-final.log`](evidence/compileall-render-input-snapshot-final.log). Prior 36/205/22 results predate render-input snapshot hardening and remain historical; their raw logs are retained unchanged.
- A later historical workspace full-suite log records **389 passed, 3 skipped** in [`evidence/pytest-full.log`](evidence/pytest-full.log). A prior PAN-42 Linear comment claimed 389 for both the workspace and clean-venv runs; that statement predates the owner correction and remains uncorrected, and no matching raw clean-venv 389 log exists. Treat the comment/claim as stale. Per owner instruction, preserve the discrepancy but do not treat 389 as the controlling verified full-suite count. Neither retained raw log is being rewritten or deleted, and no full-suite rerun was performed solely to reconcile the counts.
- The M3 feature branch has been pushed and Draft PR [#14](https://github.com/pankj2726/shorts-agent/pull/14) is open against `main`; it remains unmerged. A local commit is not production approval; a Draft PR is not production approval either. Dual-hash approval remains required: the exact rendered MP4 SHA-256 and the exact rights-manifest SHA-256. No environment flag substitutes for either hash-bound approval check.
- PAN-31 remains unmet. No VM/container, host, cloud resource, network boundary, or paid runner may be provisioned without explicit authorization.
- No production service was accessed, no external inference was executed, and no comments were read or published. No upload, database migration, merge, or deployment occurred.

The recommendations below favor keeping the existing fail-closed behavior until the owner records an explicit decision. Cost descriptions are qualitative; no vendor pricing, usage forecast, or legal opinion was researched for this handoff.

---

## D-01 — Intended publication and rights scope

**Exact decision required**\
Select the intended use scope for the channel and each published output: `personal/noncommercial`, `commercial/monetized`, or `both`. Confirm whether monetization or other commercial distribution is intended. Do not alter individual asset records merely to make them pass.

**Why necessary**\
The rights gate currently requires `commercial` or `both` for public publication. A `personal`-only grant can be recorded but does not authorize upload under the current policy. Rights terms cannot be inferred from a nonempty license label or from the fact that a file rendered successfully.

**Recommended option**\
Keep publication disabled until the owner confirms actual channel use. Then choose the **narrowest scope that matches it**; do not select `both` for convenience. If the answer is personal-only, retain the current publish block until the owner approves a reviewed policy change that explicitly supports that scope.

**Cost implications**\
No immediate infrastructure cost. Commercial-use rights, asset subscriptions, or legal review may cost more than personal-use rights; amounts are unknown and must be checked against selected providers/assets. Choosing a broader scope can reduce the set of usable free assets.

**Security and privacy implications**\
This choice does not itself send data externally, but it changes legal/exposure risk and what evidence must be retained for each asset. Keep owner/account details out of public descriptions unless required. Treat technical rights verification as evidence review, not legal clearance.

**Development remaining blocked**\
Final publication-rights policy, production rights-record acceptance, and any upload path that would rely on `personal`-only rights remain blocked. Synthetic local rendering is not publication clearance.

---

## D-02 — TTS provider, voice, and script-data boundary

**Exact decision required**\
Decide whether generated script text may be sent to edge-tts or another named TTS provider; identify the approved provider and exact voice; and approve the relevant data handling, generated-audio rights, attribution/consent terms, retention, and per-output hash-evidence process.

**Why necessary**\
A provider request transfers script text outside the local runner. A technically valid audio file does not prove that its voice, inputs, outputs, or intended use are permitted. No production voice rights record is currently approved.

**Recommended option**\
Do not call a provider until the provider/voice terms and data boundary are reviewed. If authorized later, pin one named voice, prohibit silent fallback, send only the minimum script text needed, and record exact audio SHA-256 plus provenance/terms evidence. Keep the current fail-closed rights check.

**Cost implications**\
Provider usage, subscription, rate limits, and review effort may create recurring costs; no price or volume estimate is available. Budget depends on provider, voice, video cadence, and whether commercial rights require a paid tier.

**Security and privacy implications**\
Script text and possibly account metadata leave the workspace; provider retention, logging, and processing locations must be understood. Credentials must remain secrets and never enter command-line arguments or logs. No real script/provider request is authorized by this report.

**Development remaining blocked**\
Production TTS generation and rights clearance for generated audio remain blocked. Local synthetic-tone tests may remain as test fixtures only; they are not an approved voice.

---

## D-03 — Placement and proof of required attribution

**Exact decision required**\
Choose where rights-required credits must appear: in the rendered video, the platform description/metadata, both, or another explicitly specified location. Define exact formatting and how the system proves the credit was applied to the reviewed artifact.

**Why necessary**\
The current publish check fails closed when attribution is required because the pipeline cannot attest that the required credit was placed. A credit in the wrong location or an incomplete credit may not satisfy a source's terms.

**Recommended option**\
Adopt **both description credit and visible on-screen credit as the conservative default** for assets that require attribution, while honoring any more specific license wording. Do not use an asset until its exact required wording and placement are captured and tested; do not assume that adding extra credit cures incompatible terms.

**Cost implications**\
Requires render/layout work, description-generation support, and human verification. On-screen credits consume frame space and may increase editing/review time; costs depend on the number of assets and output cadence.

**Security and privacy implications**\
Attribution makes source/creator information public and must be accurate. Avoid exposing private retrieval credentials, internal file paths, or unrelated account information in credits. Preserve evidence securely and bind the approved text to the render/metadata record.

**Development remaining blocked**\
Any rights-required attribution asset remains unpublishable until the owner chooses the destination and the system can verify the required credit. This includes applicable stock, music, font, and generated-asset records.

---

## D-04 — Scene media, stock provider, and music

**Exact decision required**\
Choose whether M3 stays deterministic-card-only, or authorize named stock/media and music sources. If authorizing a source, specify provider, API/network scope, intended use, license/attribution policy, download/retention rules, and whether commercial use is permitted.

**Why necessary**\
Cards are the current default; stock mode is opt-in and requires a complete scene mapping plus exact-file rights evidence. Provider claims or filenames alone do not establish rights. Stock and music retrieval were not exercised or approved.

**Recommended option**\
Keep deterministic cards as the only approved mode for now and leave stock/music off. Later, authorize one provider/source at a time, review its terms first, and require a hash-bound record for every downloaded asset. Do not enable a broad provider fallback.

**Cost implications**\
Cards have no per-asset API or download cost but may require more design effort. Stock/music may entail subscriptions, API quotas, paid licensing, storage, bandwidth, and human rights review. Actual costs depend on provider and use and are not estimated here.

**Security and privacy implications**\
Search keywords and request metadata may be sent to providers; downloaded files are untrusted inputs and can contain malformed media or metadata. Provider credentials and personal media must not be exposed. Keep retrieval and candidate testing off until an authorized network boundary exists.

**Development remaining blocked**\
Stock/music acquisition, the `stock` render mode for production, and publication using those assets remain blocked. Deterministic synthetic card tests can continue without external media.

---

## D-05 — Authorized approvers and approval channel

**Exact decision required**\
Name the people/roles allowed to approve, reject, and revoke an exact render; choose the real interface and identity model; and approve expiry, audit, and recovery procedures.

**Why necessary**\
The current delivery-channel registry is empty, so the normal pipeline preflight blocks. Publishing is authorized only by a persisted record bound to the exact MP4 and rights-manifest hashes. Telegram polling/callbacks are disabled and must not be treated as an approval path.

**Recommended option**\
Keep the registry empty and publication shut until there is an individually authenticated, auditable approval path with least-privilege roles, expiry, rejection, and revocation. Prefer an authenticated owner-controlled interface with MFA and immutable decision history; do not re-enable Telegram or rely on a shared token as the sole identity proof.

**Cost implications**\
A real channel requires engineering, authentication, secure secret management, notifications, audit/storage, and ongoing support. The cost depends on reuse of existing identity infrastructure; no estimate or paid-resource authorization is implied.

**Security and privacy implications**\
Approvers will see unpublished media and rights evidence. Access must be restricted; approval must bind the exact bytes and rights snapshot, resist replay, and support revocation. Tokens must not be exposed in logs or workflow command lines.

**Development remaining blocked**\
The normal production pipeline remains blocked before research/TTS/render because no channel is registered. Upload remains blocked independently by `upload_short()`'s dual-hash approval, QA, and rights checks. Do not set `APPROVAL_REQUIRED=false` to bypass the preflight.

---

## D-06 — Human review and sign-off checklist

**Exact decision required**\
Approve the required human checklist and identify who signs each video off before publication. Specify checks for caption wording/readability/safe areas, visual composition, factual accuracy, safety/policy, audio, rights, and attribution.

**Why necessary**\
Automated caption QA samples pixels on three frames; it is not OCR, semantic verification, full-cue readability review, factual review, or human sign-off. A passing QA attestation is technical evidence only.

**Recommended option**\
Require a named human to review every exact MP4 and its rights manifest before approval. Use a short versioned checklist covering every item above, record reviewer identity/time and exact hashes, and retain a rejection/regeneration path. Never substitute model output for human sign-off.

**Cost implications**\
Review time scales with output volume and may limit publishing cadence. A queue or review UI adds engineering and operational cost; no staffing or volume assumptions are made.

**Security and privacy implications**\
Reviewers need access to unpublished video and associated metadata. Restrict access and retention, and do not attach secrets, private source files, or unrelated user data to review records.

**Development remaining blocked**\
Production approval and publication remain blocked until the checklist, reviewer roles, and review evidence are agreed. Automated tests do not satisfy this decision.

---

## D-07 — State database for integration testing

**Exact decision required**\
Confirm whether local SQLite is sufficient for M3 acceptance or whether an isolated, non-production PostgreSQL test instance is required. If PostgreSQL is required, authorize its owner, scope, credentials, and lifecycle. Do not use Supabase/production by implication.

**Why necessary**\
SQLite migrations are exercised locally. PostgreSQL DDL has static assertions only; no live PostgreSQL or Supabase service was contacted. Runtime/schema behavior can differ between the adapters.

**Recommended option**\
Use local SQLite for the current offline milestone and keep all production services untouched. If the target deployment uses PostgreSQL, require a dedicated non-production test database before claiming database parity; provision it only after explicit authorization.

**Cost implications**\
SQLite has no infrastructure charge. A hosted test database can incur compute/storage, backup, network, and maintenance costs; even a short-lived instance needs an owner and cleanup plan. No cost is assumed or authorized.

**Security and privacy implications**\
The store may contain video metadata, approval identities, rights manifests, and comment-derived data. Test only with synthetic records, least-privilege credentials, restricted network access, and explicit deletion/retention rules. Do not copy production data.

**Development remaining blocked**\
A live PostgreSQL migration/integration claim and any Supabase or production write remain blocked. Local SQLite tests and static DDL checks are not blocked.

---

## D-08 — PAN-31 disposable-runner boundary

**Exact decision required**\
Confirm that a dedicated disposable runner is required (the current handoff continues to treat PAN-31 as unmet), and explicitly authorize the host/resource, engine/image selection, no-network boundary, resource limits, output retention, and any cost ceiling before provisioning.

**Why necessary**\
The Arena workspace and isolated Git worktree are not evidence of a dedicated disposable security boundary. No VM/container or network boundary exists; the runner design is policy only and has unset engine/image digests. Candidate code has not run.

**Recommended option**\
Keep PAN-31 open and provision nothing until written authorization. If authorized, use the prepared rootless OCI design with network `none`, no secrets, read-only source/dependencies/fixtures, a quota-limited output mount, enforced resource caps, and per-run destruction. If the host cannot enforce those controls or a cost ceiling, stop and keep the issue open.

**Cost implications**\
No cost has been incurred. Future costs may include a dedicated CI/VM/container host, storage, image maintenance, and operator time. PAN-31 explicitly says not to deploy the runner or add paid resources without approval; no “free” assumption is made.

**Security and privacy implications**\
The runner must not expose host credentials, home directories, engine sockets, cloud metadata, host networking, or production data. Network egress must be disabled during candidate execution; rights-cleared synthetic inputs only. The prepared policy is not runtime-validated and must not be treated as a functioning sandbox.

**Development remaining blocked**\
PAN-31 closure and all renderer-candidate runtime/compatibility/security testing remain blocked. Static source review may be cited only as static review; do not execute candidate code on the workspace host.

---

## D-09 — Comment data transfer and operator review

**Exact decision required**\
Decide whether `agent.main engage` may fetch public YouTube comments and send comment text/metadata to a named LLM provider for private draft generation. Define permitted fields, provider/data-processing terms, retention/deletion, human reviewer, and review interface. Public replies/moderation require a separate decision and authorization.

**Why necessary**\
The scheduled comment workflow is disabled and public reply/moderation writes are code-gated off, but a direct `engage` invocation can still read comments, refresh YouTube credentials, and send comment text to an LLM. Public availability does not itself authorize external inference or indefinite storage.

**Recommended option**\
Do not invoke `engage` until the owner authorizes the data transfer and review path. If authorized, minimize fields, treat comment text as untrusted input, keep outputs draft-only, set a retention/deletion period, and require human review. Keep public reply and moderation actions disabled unless separately authorized and reviewed.

**Cost implications**\
A run may consume YouTube read quota, LLM tokens/requests, database storage, and reviewer time. Cost depends on comment volume and provider pricing; no estimate is available.

**Security and privacy implications**\
Comment text, usernames, IDs, and video IDs may be personal or sensitive and would leave the environment for inference. User-supplied text can contain prompt-injection attempts. Minimize identifiers, restrict access/retention, protect provider credentials, and do not return model text to the public automatically.

**Development remaining blocked / operational restriction**\
No comment-read or inference run is authorized until the owner decides. The manual `agent.main engage` command still exists and is **not code-disabled**; do not invoke it while this decision is open. Public reply/moderation remain separately code-gated off regardless of any draft-data decision.

---

## Cross-cutting open sign-off — rights-review authority

This is surfaced by the risk register but is not a separately numbered D-item there.

**Exact decision required**\
Name who may mark rights evidence as technically reviewed and decide whether qualified legal/compliance review is required before commercial/public use of voices, stock, music, fonts, and generated assets. Confirm that `verification.status: verified` is not treated as legal clearance.

**Why necessary**\
The code can verify file hashes and required evidence fields; it cannot determine legal interpretation or organization-wide authorization. The risk register explicitly leaves owner/legal review open.

**Recommended option**\
Require a named rights reviewer and keep technical verification separate from legal/owner approval. Obtain qualified review for terms whose commercial, derivative, attribution, or voice-consent scope is unclear. Keep the publish gate closed until appropriate evidence and approvals exist.

**Cost implications**\
Reviewer time and potentially legal/compliance review. Cost and timing depend on the provider/asset set; no quote or legal conclusion is provided.

**Security and privacy implications**\
Share only the terms, license evidence, and minimum asset metadata needed for review. Store review records with restricted access; do not include secrets or unnecessary personal media.

**Development remaining blocked**\
A technical `verified` flag alone cannot clear production rights or publication. Rights-sensitive production assets and commercial/public release remain blocked until the review authority and policy are explicit.

---

## Decision dependency summary

| Owner action | What it can unblock (after implementation and validation) |
|---|---|
| D-01 through D-04 plus rights-review authority | A documented rights policy and eligibility for specific production voices/media; not automatic clearance of any asset |
| D-05 and D-06 | A real human approval channel and review gate; not an upload until exact-hash QA/rights verification passes |
| D-07 | Only an authorized isolated PostgreSQL integration/migration test; no production DB access |
| D-08 | Provisioning and validation of a disposable runner; then candidate runtime tests may be considered |
| D-09 | A narrowly scoped comment-read/draft workflow after data-transfer approval; it does not authorize public replies/moderation |

## Owner response checklist

- [ ] D-01: usage scope and monetization intent recorded.
- [ ] D-02: provider/voice and script-data boundary approved or explicitly declined.
- [ ] D-03: attribution placement and evidence requirement approved.
- [ ] D-04: cards-only confirmed or named media/music sources approved.
- [ ] D-05: approvers and auditable approval channel named.
- [ ] D-06: human review checklist and sign-off roles approved.
- [ ] D-07: SQLite-only acceptance confirmed or isolated test PostgreSQL authorized.
- [ ] D-08: disposable-runner boundary and resource/cost ceiling explicitly authorized; until then PAN-31 remains open.
- [ ] D-09: comment data transfer/review scope approved or direct engagement remains unused.
- [ ] Rights-review authority: reviewer/legal requirement and meaning of `verified` confirmed.

**Until these are resolved:** keep the M3 branch isolated and unmerged; keep PAN-31 unmet; preserve the dual-hash approval gate; do not provision infrastructure, access production services, run external inference, read/publish comments, upload content, merge, or deploy.
