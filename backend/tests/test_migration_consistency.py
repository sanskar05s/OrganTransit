import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_migrations_match_full_schema_baseline():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_migrations.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
