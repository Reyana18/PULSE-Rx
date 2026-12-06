#!/usr/bin/env python3
"""verify_full_run.py (5 Dec 2026) - the ablation copy with ABLATE unset (runs/full) must reproduce the engine run (engine/) exactly
before any ablation is run. Checks: byte-identical ORDER_RESULTS / DRUG_COURSE_RESULTS / STAY_RESULTS, and the published label
distribution 63.3 / 14.3 / 10.0 / 0.1 / 12.3 % (PASS / INFO / WARN / CRITICAL / NOT CHECKED). Exit code 1 if anything differs.
Writes context_ablation/logs/verify_full.txt."""
import hashlib, os, sys, pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C
A = C.ABLATION_DIR; REF = C.ENGINE_DIR; NEW = A + "/runs/full"
md5 = lambda p: hashlib.md5(open(p, "rb").read()).hexdigest()
L, ok = [], True
for f in ("ORDER_RESULTS.csv", "DRUG_COURSE_RESULTS.csv", "STAY_RESULTS.csv"):
    s = md5(REF + "/" + f) == md5(NEW + "/" + f); ok &= s; L.append("%-25s byte-identical to the engine run (engine/): %s" % (f, "YES" if s else "NO"))
P = pd.read_csv(NEW + "/ORDER_RESULTS.csv", usecols=["priority"], dtype=str).priority
PUB = {"PASS": 63.3, "INFO": 14.3, "WARN": 10.0, "CRITICAL": 0.1, "NOT CHECKED": 12.3}
L.append("orders: %d (expected 1,779,883)" % len(P)); ok &= len(P) == 1779883
for k, v in PUB.items():
    n = int((P == k).sum()); pct = 100 * n / len(P); s = round(pct, 1) == v; ok &= s
    L.append("%-12s %9d  %.2f%%  published %.1f%%  %s" % (k, n, pct, v, "match" if s else "DIFFERENT"))
L.append("RESULT: " + ("REPRODUCED - ablations may run" if ok else "NOT REPRODUCED - STOP, do not run ablations"))
print("\n".join(L)); open(A + "/logs/verify_full.txt", "w").write("\n".join(L) + "\n"); sys.exit(0 if ok else 1)
