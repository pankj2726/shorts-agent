#!/usr/bin/env python3
"""Retired legacy entry point; refuses to bypass current pipeline gates.

The original Phase 3 script used an obsolete render contract, called TTS and
stock providers directly, updated render QA state outside the orchestrator, and
attempted Telegram notification. It is intentionally inert until a reviewed
replacement is authorized and migrated to the current approval/rights flow.
"""
from __future__ import annotations

import sys


def main() -> int:
    print(
        "Refusing to run retired scripts/generate_phase3.py: it bypasses the "
        "current rights, QA-attestation, and approval gates. No database, "
        "provider, renderer, or notification action was attempted.",
        file=sys.stderr,
    )
    print(
        "Use the current pipeline only after its owner-approved prerequisites "
        "and authorization gates are satisfied.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
