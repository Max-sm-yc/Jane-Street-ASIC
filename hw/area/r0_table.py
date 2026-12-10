#!/usr/bin/env python3
"""Markdown table for the R0 study: r0_table.py name=stat.json ... (yosys hierarchical stat -json)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from area_budget import load  # noqa: E402

print("| variant | engine own | crc_bank (each) | fifo32 (each) | line_tx | line_rx | per-engine total |")
print("|---|---|---|---|---|---|---|")
for arg in sys.argv[1:]:
    name, path = arg.split("=", 1)
    i = load(path)
    top = i["engine_skeleton"]
    print(f"| {name} | {top['own']:,.0f} | {i['crc_bank']['area']:,.0f} | {i['fifo32']['area']:,.0f} "
          f"| {i['line_tx']['area']:,.0f} | {i['line_rx']['area']:,.0f} | **{top['area']:,.0f}**")
