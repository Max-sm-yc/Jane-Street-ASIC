#!/usr/bin/env python3
"""Area budget check on a yosys hierarchical `stat -json` file (abc -liberty typ).

Budgets (docs/superpowers/plans/2026-12-10-phase2-rtl.md, Global Constraints):
  - module `engine`, hierarchical area per instance: <= 130000 um2 at N=2, <= 90000 um2 at N=3
  - shared logic (spi_target, regmap, dmem_tdm, pinmux, sync2, crossbar), summed: <= 60000 um2
A module whose hierarchy has no cells (empty shell) is skipped, not failed.
Exit status 1 when a checked budget is exceeded.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

ENGINE_LIMIT = {2: 130_000.0, 3: 90_000.0}
SHARED_MODULES = ("spi_target", "regmap", "dmem_tdm", "pinmux", "sync2", "crossbar")
SHARED_LIMIT = 60_000.0


def base_name(raw: str) -> str:
    """'\\engine' -> 'engine'; '$paramod$h\\fifo\\DEPTH=2' -> 'fifo'."""
    parts = [p for p in re.split(r"\\", raw) if p]
    parts = [p for p in parts if not p.startswith("$") and "=" not in p]
    return parts[-1] if parts else raw


def load(path: str) -> dict[str, dict]:
    """name -> {area (hier. total), own, cells (hier. total cells), kids {name: count}}."""
    mods = json.load(open(path))["modules"]
    info: dict[str, dict] = {}
    for raw, m in mods.items():
        info[base_name(raw)] = {"area": float(m.get("area", 0)), "cells": int(m.get("num_cells", 0)),
                                "by_type": m.get("num_cells_by_type", {})}
    for i in info.values():
        # submodule instances appear in num_cells_by_type under the module's own name
        i["kids"] = {base_name(k): v for k, v in i.pop("by_type").items() if base_name(k) in info}
    for n, i in info.items():
        i["own"] = i["area"] - sum(info[k]["area"] * c for k, c in i["kids"].items() if k in info)
    return info


def hier_cells(info: dict[str, dict], name: str) -> int:
    i = info[name]
    return i["cells"] + sum(hier_cells(info, k) * c for k, c in i["kids"].items() if k in info)


def check(info: dict[str, dict], n: int) -> int:
    rc = 0
    if "engine" not in info or hier_cells(info, "engine") <= 6:
        print("area_budget: engine is an empty shell, skipping engine budget")
    else:
        a, lim = info["engine"]["area"], ENGINE_LIMIT[n]
        ok = a <= lim
        print(f"area_budget: engine {a:,.0f} um2 (limit {lim:,.0f} at N={n}) {'ok' if ok else 'OVER BUDGET'}")
        rc |= not ok
    shared, seen = 0.0, False
    for m in SHARED_MODULES:
        if m in info and hier_cells(info, m) > 6:
            top_count = sum(i["kids"].get(m, 0) for i in info.values()) or 1
            shared += info[m]["area"] * top_count
            seen = True
    if not seen:
        print("area_budget: shared modules are empty shells, skipping shared budget")
    else:
        ok = shared <= SHARED_LIMIT
        print(f"area_budget: shared {shared:,.0f} um2 (limit {SHARED_LIMIT:,.0f}) {'ok' if ok else 'OVER BUDGET'}")
        rc |= not ok
    return int(rc)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("json")
    ap.add_argument("--n", type=int, choices=sorted(ENGINE_LIMIT), default=2, help="engine count (default 2)")
    a = ap.parse_args()
    return check(load(a.json), a.n)


if __name__ == "__main__":
    sys.exit(main())
