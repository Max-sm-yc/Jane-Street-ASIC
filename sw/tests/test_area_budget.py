import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "area_budget.py"


def run(tmp_path, engine_area, n=2):
    mods = {
        "\\engine": {"area": engine_area, "num_cells": 100, "num_cells_by_type": {"\\crc_bank": 2}},
        "\\crc_bank": {"area": 10.0, "num_cells": 50, "num_cells_by_type": {}},
        "\\top": {"area": engine_area * 2, "num_cells": 3, "num_cells_by_type": {"\\engine": 2}},
    }
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"modules": mods}))
    return subprocess.run([sys.executable, str(SCRIPT), str(f), "--n", str(n)], capture_output=True, text=True)


def test_within_budget(tmp_path):
    assert run(tmp_path, 129_000).returncode == 0


def test_over_budget_fails(tmp_path):
    r = run(tmp_path, 131_000)
    assert r.returncode == 1 and "OVER BUDGET" in r.stdout


def test_n3_limit(tmp_path):
    assert run(tmp_path, 95_000, n=3).returncode == 1
    assert run(tmp_path, 89_000, n=3).returncode == 0


def test_empty_shell_skipped(tmp_path):
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"modules": {"\\engine": {"num_cells": 0}}}))
    r = subprocess.run([sys.executable, str(SCRIPT), str(f)], capture_output=True, text=True)
    assert r.returncode == 0 and "skipping" in r.stdout
