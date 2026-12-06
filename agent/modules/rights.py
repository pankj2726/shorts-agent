"""Fail-closed, hash-bound rights evidence for files consumed by a render.

A legacy ``assets.license`` string is a declaration, not evidence.  This module
only accepts a separate, reviewed JSON record whose subject SHA-256 matches the
bytes being used and whose evidence file is still present and unchanged.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
ASSET_RIGHTS_ROOT = REPOSITORY_ROOT / "assets" / "rights"
RECORDS_DIRNAME = "records"
SCHEMA_VERSION = 1
ALLOWED_ASSET_TYPES = {"audio", "font", "image", "other", "video", "voice"}
ALLOWED_PROVENANCE_KINDS = {
    "first_party", "generated", "licensed", "package", "public_domain", "provider"
}
ALLOWED_ACTIONS = {"render", "platform_upload", "public_distribution"}
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class RightsError(ValueError):
    """Missing, invalid, ambiguous, or insufficient rights evidence."""


def sha256_file(path: str | Path) -> str:
    """Hash one regular, non-symlink file without loading it all into memory."""
    candidate = Path(path)
    if candidate.is_symlink():
        raise RightsError(f"rights: symlinks are not accepted for asset/evidence files: {candidate}")
    try:
        if not candidate.is_file():
            raise RightsError(f"rights: required file is missing or not regular: {candidate}")
        digest = hashlib.sha256()
        with candidate.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as exc:
        raise RightsError(f"rights: cannot read required file {candidate}: {exc}") from exc
    return digest.hexdigest()


def canonical_json_sha256(value: Any) -> str:
    """Stable digest for a JSON value stored in a QA report."""
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _rights_root() -> Path:
    configured = Path(ASSET_RIGHTS_ROOT)
    if configured.is_symlink():
        raise RightsError("rights: configured rights registry must not be a symlink")
    return configured.resolve()


def _records_dir() -> Path:
    return _rights_root() / RECORDS_DIRNAME


def _safe_relative_file(root: Path, relative: str, label: str) -> Path:
    if not isinstance(relative, str):
        raise RightsError(f"rights: {label} path must be a string")
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts or not relative.strip():
        raise RightsError(f"rights: {label} path must be a non-empty relative path")
    candidate = root / rel
    # Do not follow symlinks even when the resolved path would stay in-root.
    cursor = root
    for part in rel.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise RightsError(f"rights: symlink in {label} path is not accepted: {relative}")
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root.resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise RightsError(f"rights: {label} path is missing or escapes the registry: {relative}") from exc
    if not resolved.is_file():
        raise RightsError(f"rights: {label} is not a regular file: {relative}")
    return resolved


def _require_keys(obj: Any, keys: set[str], label: str) -> dict:
    if not isinstance(obj, dict):
        raise RightsError(f"rights: {label} must be an object")
    actual = set(obj)
    missing = keys - actual
    extra = actual - keys
    if missing or extra:
        details = []
        if missing:
            details.append("missing " + ", ".join(sorted(missing)))
        if extra:
            details.append("unknown " + ", ".join(sorted(extra)))
        raise RightsError(f"rights: {label} has " + "; ".join(details))
    return obj


def _nonempty_string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RightsError(f"rights: {label} must be a non-empty string")
    return value.strip()


def validate_record(record: Any) -> dict:
    """Validate the supported v1 rights record; unknown fields fail closed."""
    _require_keys(
        record,
        {"schema_version", "subject", "provenance", "license", "permissions", "restrictions", "verification"},
        "record",
    )
    if record["schema_version"] != SCHEMA_VERSION:
        raise RightsError(f"rights: unsupported schema_version {record['schema_version']!r}")

    subject = _require_keys(record["subject"], {"sha256", "asset_type", "filename"}, "subject")
    if not isinstance(subject["sha256"], str) or not _SHA256.fullmatch(subject["sha256"]):
        raise RightsError("rights: subject.sha256 must be a lowercase SHA-256 digest")
    if not isinstance(subject["asset_type"], str) or subject["asset_type"] not in ALLOWED_ASSET_TYPES:
        raise RightsError(f"rights: unsupported subject.asset_type {subject['asset_type']!r}")
    _nonempty_string(subject["filename"], "subject.filename")

    provenance = _require_keys(
        record["provenance"], {"kind", "reference", "item_id", "creator"}, "provenance"
    )
    if not isinstance(provenance["kind"], str) or provenance["kind"] not in ALLOWED_PROVENANCE_KINDS:
        raise RightsError(f"rights: unsupported provenance.kind {provenance['kind']!r}")
    for key in ("reference", "item_id", "creator"):
        _nonempty_string(provenance[key], f"provenance.{key}")

    license_info = _require_keys(
        record["license"], {"id", "uri", "evidence_path", "evidence_sha256"}, "license"
    )
    license_id = _nonempty_string(license_info["id"], "license.id")
    if license_id.casefold() in {"unknown", "unverified", "n/a", "none"}:
        raise RightsError("rights: license.id is not evidence of a license")
    _nonempty_string(license_info["uri"], "license.uri")
    if not isinstance(license_info["evidence_sha256"], str) or not _SHA256.fullmatch(
        license_info["evidence_sha256"]
    ):
        raise RightsError("rights: license.evidence_sha256 must be a lowercase SHA-256 digest")

    permissions = _require_keys(
        record["permissions"], {"actions", "usage", "attribution_required", "attribution_text"}, "permissions"
    )
    actions = permissions["actions"]
    if (
        not isinstance(actions, list)
        or not actions
        or any(not isinstance(action, str) or action not in ALLOWED_ACTIONS for action in actions)
    ):
        raise RightsError("rights: permissions.actions must list supported, explicit actions")
    if len(actions) != len(set(actions)):
        raise RightsError("rights: permissions.actions contains duplicates")
    if not isinstance(permissions["usage"], str) or permissions["usage"] not in {"personal", "commercial", "both"}:
        raise RightsError("rights: permissions.usage must be personal, commercial, or both")
    if not isinstance(permissions["attribution_required"], bool):
        raise RightsError("rights: permissions.attribution_required must be boolean")
    attribution = permissions["attribution_text"]
    if attribution is not None and not isinstance(attribution, str):
        raise RightsError("rights: permissions.attribution_text must be string or null")
    if permissions["attribution_required"] and not (attribution or "").strip():
        raise RightsError("rights: required attribution text is missing")

    restrictions = record["restrictions"]
    if not isinstance(restrictions, list) or any(not isinstance(item, str) for item in restrictions):
        raise RightsError("rights: restrictions must be an array of strings")

    verification = _require_keys(
        record["verification"], {"status", "verified_by", "verified_at", "method"}, "verification"
    )
    if not isinstance(verification["status"], str) or verification["status"] not in {"verified", "pending", "rejected"}:
        raise RightsError("rights: verification.status must be verified, pending, or rejected")
    for key in ("verified_by", "verified_at", "method"):
        _nonempty_string(verification[key], f"verification.{key}")
    try:
        verified_at = datetime.fromisoformat(verification["verified_at"].replace("Z", "+00:00"))
        if verified_at.tzinfo is None or verified_at.utcoffset() is None:
            raise ValueError("timezone offset is required")
    except ValueError as exc:
        raise RightsError("rights: verification.verified_at must be an ISO-8601 timestamp") from exc
    return record


def _load_record_file(record_path: Path) -> tuple[dict, str]:
    try:
        raw = record_path.read_bytes()
        record = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RightsError(f"rights: invalid or unreadable record {record_path}: {type(exc).__name__}") from exc
    return validate_record(record), hashlib.sha256(raw).hexdigest()


def _evidence_digest(record: dict) -> str:
    evidence = _safe_relative_file(_rights_root(), record["license"]["evidence_path"], "license evidence")
    actual = sha256_file(evidence)
    expected = record["license"]["evidence_sha256"]
    if actual != expected:
        raise RightsError(
            f"rights: evidence digest mismatch for {record['subject']['filename']} "
            f"(expected {expected}, got {actual})"
        )
    return actual


def _matching_records(subject_sha256: str) -> list[Path]:
    records_dir = _records_dir()
    if records_dir.is_symlink():
        raise RightsError("rights: records directory must not be a symlink")
    if not records_dir.is_dir():
        return []
    matches = []
    for path in sorted(records_dir.glob("*.json")):
        if path.is_symlink():
            raise RightsError(f"rights: symlink record is not accepted: {path.name}")
        try:
            record, _ = _load_record_file(path)
        except RightsError:
            # A malformed unrelated record makes the registry ambiguous: don't
            # ignore it and accidentally select a permissive duplicate.
            raise
        if record["subject"]["sha256"] == subject_sha256:
            matches.append(path)
    return matches


def _snapshot_entry(record_path: Path, record: dict, record_sha256: str) -> dict:
    root = _rights_root()
    try:
        relative = record_path.resolve(strict=True).relative_to(root.resolve(strict=True)).as_posix()
    except (OSError, ValueError) as exc:
        raise RightsError("rights: record file is outside the configured rights registry") from exc
    evidence_digest = _evidence_digest(record)
    return {
        "subject_sha256": record["subject"]["sha256"],
        "asset_type": record["subject"]["asset_type"],
        "record_path": relative,
        "record_sha256": record_sha256,
        "evidence_sha256": evidence_digest,
        "actions": sorted(record["permissions"]["actions"]),
        "usage": record["permissions"]["usage"],
        "attribution_required": record["permissions"]["attribution_required"],
        "attribution_text": record["permissions"]["attribution_text"],
    }


def check_asset(path: str | Path, asset_type: str, action: str = "render") -> dict:
    """Verify one asset's bytes, provenance, license evidence, and action grant."""
    if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
        raise RightsError(f"rights: unsupported action {action!r}")
    actual_sha256 = sha256_file(path)
    matches = _matching_records(actual_sha256)
    if not matches:
        raise RightsError(
            f"rights: no provenance-backed record for {asset_type} asset "
            f"sha256:{actual_sha256}; refusing {action}"
        )
    if len(matches) != 1:
        raise RightsError(
            f"rights: ambiguous evidence: {len(matches)} records match asset sha256:{actual_sha256}"
        )
    record, record_sha256 = _load_record_file(matches[0])
    if record["subject"]["asset_type"] != asset_type:
        raise RightsError(
            f"rights: asset type mismatch for sha256:{actual_sha256}: "
            f"record says {record['subject']['asset_type']}, caller says {asset_type}"
        )
    if record["verification"]["status"] != "verified":
        raise RightsError(
            f"rights: evidence status is {record['verification']['status']!r}, not verified"
        )
    if action not in record["permissions"]["actions"]:
        raise RightsError(f"rights: {asset_type} asset has no explicit {action!r} grant")
    _evidence_digest(record)
    return _snapshot_entry(matches[0], record, record_sha256)


def check_assets(assets: Iterable[dict], action: str = "render") -> list[dict]:
    """Verify an explicit set of ``{path, asset_type}`` dependencies."""
    entries: dict[tuple[str, str], dict] = {}
    for asset in assets:
        if not isinstance(asset, dict):
            raise RightsError("rights: dependency must be an object")
        path = asset.get("path")
        asset_type = asset.get("asset_type")
        if not isinstance(path, (str, Path)) or not str(path).strip():
            raise RightsError("rights: dependency path is missing")
        if not isinstance(asset_type, str) or asset_type not in ALLOWED_ASSET_TYPES:
            raise RightsError(f"rights: dependency asset_type is missing or invalid: {asset_type!r}")
        entry = check_asset(path, asset_type, action)
        entries[(entry["subject_sha256"], entry["asset_type"])] = entry
    if not entries:
        raise RightsError("rights: render has no declared, verified media dependencies")
    return [entries[key] for key in sorted(entries)]


def verify_snapshot(
    snapshot: Any,
    actions: str | Iterable[str],
    *,
    required_usage: str | None = None,
    attribution_satisfied: bool = False,
) -> tuple[bool, str]:
    """Revalidate recorded evidence at QA/approval/publish time.

    The subject file is checked when rendering. Later gates re-check its exact
    digest, the rights record, and the evidence document without requiring
    temporary input media to remain beside the final MP4. A caller may also
    require a use scope (for example, commercial publication); personal-only
    grants do not authorize that scope. Publication attribution is fail-closed
    until the caller can prove the required credit was applied.
    """
    if isinstance(actions, str):
        required = [actions]
    else:
        try:
            required = list(actions)
        except TypeError:
            return False, "rights: invalid required action set"
    if not required or any(not isinstance(action, str) or action not in ALLOWED_ACTIONS for action in required):
        return False, "rights: invalid required action set"
    if required_usage is not None and (
        not isinstance(required_usage, str)
        or required_usage not in {"personal", "commercial", "both"}
    ):
        return False, "rights: invalid required usage scope"
    if not isinstance(attribution_satisfied, bool):
        return False, "rights: attribution_satisfied must be boolean"
    if not isinstance(snapshot, list) or not snapshot:
        return False, "rights: empty or malformed rights snapshot"
    seen: set[tuple[str, str]] = set()
    try:
        for item in snapshot:
            if not isinstance(item, dict):
                raise RightsError("rights snapshot entry is not an object")
            subject_sha = item.get("subject_sha256")
            asset_type = item.get("asset_type")
            if not isinstance(subject_sha, str) or not _SHA256.fullmatch(subject_sha):
                raise RightsError("invalid subject digest in rights snapshot")
            if not isinstance(asset_type, str) or asset_type not in ALLOWED_ASSET_TYPES:
                raise RightsError("invalid asset type in rights snapshot")
            key = (subject_sha, asset_type)
            if key in seen:
                raise RightsError("duplicate asset in rights snapshot")
            seen.add(key)
            record_path = _safe_relative_file(_rights_root(), item.get("record_path", ""), "record")
            record, record_sha = _load_record_file(record_path)
            if record_sha != item.get("record_sha256"):
                raise RightsError(f"record changed since render for sha256:{subject_sha}")
            if record["subject"]["sha256"] != subject_sha or record["subject"]["asset_type"] != asset_type:
                raise RightsError("record subject does not match the rights snapshot")
            if record["verification"]["status"] != "verified":
                raise RightsError("record is no longer verified")
            evidence_digest = _evidence_digest(record)
            if evidence_digest != item.get("evidence_sha256"):
                raise RightsError("evidence changed since render")
            permissions = record["permissions"]
            for action in required:
                if action not in permissions["actions"]:
                    raise RightsError(f"asset sha256:{subject_sha} lacks {action!r} permission")
            if item.get("actions") != sorted(permissions["actions"]):
                raise RightsError("snapshot actions do not match the current rights record")
            if item.get("usage") != permissions["usage"]:
                raise RightsError("snapshot usage does not match the current rights record")
            if item.get("attribution_required") != permissions["attribution_required"]:
                raise RightsError("snapshot attribution flag does not match the current rights record")
            if item.get("attribution_text") != permissions["attribution_text"]:
                raise RightsError("snapshot attribution text does not match the current rights record")
            if required_usage is not None:
                allowed_usages = {
                    "personal": {"personal", "both"},
                    "commercial": {"commercial", "both"},
                    "both": {"both"},
                }
                if permissions["usage"] not in allowed_usages[required_usage]:
                    raise RightsError(
                        f"asset sha256:{subject_sha} is licensed for {permissions['usage']!r} use, "
                        f"not {required_usage!r} use"
                    )
            if (
                "public_distribution" in required
                and permissions["attribution_required"]
                and not attribution_satisfied
            ):
                raise RightsError(
                    f"asset sha256:{subject_sha} requires attribution, which the publish path has not applied"
                )
            # Also detect another matching record added after the snapshot.
            matches = _matching_records(subject_sha)
            if len(matches) != 1 or matches[0].resolve() != record_path.resolve():
                raise RightsError(f"ambiguous or replaced rights record for sha256:{subject_sha}")
    except RightsError as exc:
        return False, f"rights: {exc}"
    return True, "rights snapshot and evidence verified"
