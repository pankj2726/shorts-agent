"""The obsolete Phase 3 script cannot bypass the current pipeline gates."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def test_legacy_phase3_entrypoint_refuses_without_side_effects(tmp_path):
    root = Path(__file__).resolve().parent.parent
    script = root / "scripts" / "generate_phase3.py"
    env = {
        **os.environ,
        "GEMINI_API_KEY": "test-provider-key-not-real",
        "YT_REFRESH_TOKEN": "test-youtube-token-not-real",
        "PEXELS_API_KEY": "test-stock-key-not-real",
        "TELEGRAM_BOT_TOKEN": "test-telegram-token-not-real",
        "DATABASE_URL": "postgresql://invalid.invalid/example",
    }

    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert result.returncode == 2
    assert "Refusing to run retired" in result.stderr
    assert "No database, provider, renderer, or notification action was attempted" in result.stderr
    assert list(tmp_path.iterdir()) == []
    assert "test-provider-key-not-real" not in result.stdout + result.stderr
