#!/usr/bin/env python3
"""Feasibility table for N engines (256x32 IMEM each) + one DMEM on the 8x4 core.
Inputs are measured: LEF SIZEs, core bbox from runs/wokwi/13-openroad-floorplan, engine area from synth.sh.
Usage: python3 hw/area/placement.py [engine_area_um2]
"""
import math, sys

ENGINE = float(sys.argv[1]) if len(sys.argv) > 1 else 113454.17   # synth.sh base, um2
PAD = 1.36          # measured on A3 stub: yosys 25,387 -> final stdcell 34,535 um2 (buffers, hold fix, CTS, taps)
HOST = 50_000.0      # host IF + crossbar + DMEM arbitration, um2 (brief)
CORE = (2.88, 3.78, 1721.28, 706.86)   # core bbox um (floorplan log)
CORE_AREA = (CORE[2]-CORE[0])*(CORE[3]-CORE[1])
W = 416.64
H = {256: 118.78, 512: 191.34, 1024: 336.46, 2048: 626.7}   # LEF SIZE heights, all 416.64 wide
PITCH, X0 = 44.96, 3.36
COLS = [X0 + k*PITCH for k in (0, 10, 20)]   # 10 stripes = 449.6 >= W; col3 (k=30) ends 1768.8 > core
ROW = 3.78
CHANNEL_MIN = 60.0   # assumed routing channel between stacked macros
TARGET_DENSITY = 0.60  # PL_TARGET_DENSITY_PCT

def top_y(h):
    return ROW*math.floor((CORE[3]-h)/ROW + 1e-9)

def layout(n, d):
    """Return list of (name, x, y, orient, w, h) or None."""
    hi, hd = H[256], H[d]
    m = []
    slots = [(0, 'B'), (1, 'B'), (0, 'T'), (1, 'T')]   # IMEM slots: cols 0,1 bottom then top
    for i in range(n):
        c, r = slots[i]
        if r == 'B': m.append((f'core.imem{i}', COLS[c], CORE[1], 'FS', W, hi))
        else:        m.append((f'core.imem{i}', COLS[c], top_y(hi), 'N', W, hi))
    # DMEM in column 2 (own column, pins toward the logic band)
    if d == 2048: m.append(('core.dmem', COLS[2], CORE[1], 'FS', W, hd))
    else:         m.append(('core.dmem', COLS[2], top_y(hd), 'N', W, hd))
    return m

def check(m):
    probs = []
    for a in m:
        if a[1] < CORE[0] or a[1]+a[4] > CORE[2] or a[2] < CORE[1] or a[2]+a[5] > CORE[3]+1e-6:
            probs.append(f'{a[0]} outside core')
        if abs(((a[1]-X0)/PITCH) - round((a[1]-X0)/PITCH)) > 1e-6: probs.append(f'{a[0]} off stripe grid')
    for i, a in enumerate(m):
        for b in m[i+1:]:
            ox = min(a[1]+a[4], b[1]+b[4]) - max(a[1], b[1])
            oy = min(a[2]+a[5], b[2]+b[5]) - max(a[2], b[2])
            if ox > 0 and oy > 0: probs.append(f'{a[0]}/{b[0]} overlap')
            if ox > 0 and oy <= 0 and -oy < CHANNEL_MIN: probs.append(f'{a[0]}/{b[0]} channel {-oy:.0f} um')
            if oy > 0 and ox <= 0 and -ox < 30: probs.append(f'{a[0]}/{b[0]} x gap {-ox:.0f} um')
    return probs

print(f'core {CORE_AREA:,.0f} um2; engine {ENGINE:,.0f}; PAD {PAD}; host {HOST:,.0f}')
print('| N | DMEM | macros um2 | std raw um2 | util raw % | std xPAD um2 | util xPAD % | std density in free area (xPAD) % | feasible | placement (x,y,orient) |')
print('|---|---|---|---|---|---|---|---|---|---|')
for n in (2, 3, 4):
    for d in (512, 1024, 2048):
        m = layout(n, d)
        probs = check(m)
        mac = sum(a[4]*a[5] for a in m)
        std = n*ENGINE + HOST
        stdp = std*PAD
        free = CORE_AREA - mac
        dens = stdp/free
        feas = 'yes' if not probs and dens <= TARGET_DENSITY else ('density' if not probs else 'NO: ' + '; '.join(probs))
        pl = '; '.join(f'{a[0]} ({a[1]:.2f}, {a[2]:.2f}, {a[3]})' for a in m)
        print(f'| {n} | {d}x32 | {mac:,.0f} | {std:,.0f} | {(std+mac)/CORE_AREA*100:.1f} | {stdp:,.0f} | {(stdp+mac)/CORE_AREA*100:.1f} | {dens*100:.1f} | {feas} | {pl} |')
