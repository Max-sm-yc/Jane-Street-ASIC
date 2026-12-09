#!/usr/bin/env python3
"""Emit LibreLane metrics as GitHub ::notice annotations (<4000 chars each)."""
import glob, json, os, re, subprocess, sys


def notice(title, body):
    body = body.strip()[:3800]
    body = body.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::notice title={title}::{body}")


def sh(cmd):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60).stdout
    except Exception as e:  # noqa
        return f"err {e}"


run = "runs/wokwi"
notice("run-layout", sh(f"ls {run} {run}/final 2>&1 | head -60"))

for mp in glob.glob(f"{run}/final/metrics.json"):
    m = json.load(open(mp))
    keys = sorted(k for k in m if re.search(
        r"area|util|count__stdcell|instance__count|timing__(setup|hold)__(ws|tns)|design__die|design__core|route__wirelength|power__total|irdrop", k))
    lines = [f"{k} = {m[k]}" for k in keys]
    chunk, n = [], 0
    for ln in lines:
        if sum(len(x) + 1 for x in chunk) + len(ln) > 3500:
            n += 1
            notice(f"metrics {n}", "\n".join(chunk))
            chunk = []
        chunk.append(ln)
    n += 1
    notice(f"metrics {n}", "\n".join(chunk))

# worst setup paths from signoff STA reports
rpts = sorted(set(glob.glob(f"{run}/*/*/*.rpt") + glob.glob(f"{run}/*/*.rpt") + glob.glob(f"{run}/final/**/*.rpt", recursive=True)))
sta = [r for r in rpts if re.search(r"sta|signoff|max", r) and re.search(r"max|setup", os.path.basename(r))]
notice("sta-reports", "\n".join(sta[:60]) or "none; all rpt:\n" + "\n".join(rpts[:60]))
for r in sta[:6]:
    txt = open(r, errors="replace").read()
    paths = re.findall(r"Startpoint: (\S+).*?Endpoint: (\S+).*?(?:slack \((?:MET|VIOLATED)\)|-?\d+\.\d+\s+slack)", txt, re.S)
    slacks = re.findall(r"(-?\d+\.\d+)\s+slack", txt)
    out = [f"{r}"]
    for i, (s, e) in enumerate(paths[:3]):
        out.append(f"{i+1}: {s} -> {e} slack {slacks[i] if i < len(slacks) else '?'}")
    notice(f"sta {os.path.basename(os.path.dirname(r))}/{os.path.basename(r)}", "\n".join(out))

nl = glob.glob(f"{run}/final/nl/*.nl.v") + glob.glob(f"{run}/final/pnl/*.pnl.v")
notice("macro-instance", sh("grep -h 'RM_IHPSG13' " + " ".join(nl) + " | head -20") or "no match")
notice("librelane-version", sh("librelane --version 2>&1; pip show librelane 2>&1 | head -3; pip3 list 2>/dev/null | grep -i -E 'librelane|openlane'"))
