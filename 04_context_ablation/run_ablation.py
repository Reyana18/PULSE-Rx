#!/usr/bin/env python3
"""run_ablation.py - runs the leave-one-input-out ablation (replaces the shell runner of the original analysis).
1. builds the engine copy with the ABLATE switch (build_ablation_engine.py), if not built yet;
2. runs the copy with no input switched off (runs/full; FAST_OUTPUT=1 DUMP_EXTRA=1, as in the original analysis);
3. verify_full_run.py: runs/full must be byte-identical to the engine run in engine/ and give the published label distribution
   (63.3 / 14.3 / 10.0 / 0.1 / 12.3 %); if not, the ablations are NOT run;
4. runs the 6 ablations (route, age, weight, crcl, indication, loading; FAST_OUTPUT=1), PARALLEL at a time (default 2; each run needs about 4.3 GB RAM).
Outputs: OUTPUT_DIR/context_ablation/runs/<name>/, logs/<name>.log. Existing runs are never overwritten. Then run analyse_context_inputs.py."""
import os, sys, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); import pulse_config as C
HERE = os.path.dirname(os.path.abspath(__file__)); A = C.ABLATION_DIR; ENG = os.path.join(A, "pulse_rx_engine_ablate.py")
INPUTS = ["route", "age", "weight", "crcl", "indication", "loading"]; PAR = int(os.environ.get("PARALLEL", 2))
os.makedirs(A + "/logs", exist_ok=True); os.makedirs(A + "/runs", exist_ok=True)
if not os.path.exists(ENG): subprocess.run([sys.executable, os.path.join(HERE, "build_ablation_engine.py")], check=True)
def start(name, extra):
    out = os.path.join(A, "runs", name)
    if os.path.exists(out): print("exists, not overwritten: runs/" + name); return None
    env = dict(os.environ, OUT_DIR=out, FAST_OUTPUT="1", **extra); env.pop("ABLATE", None)
    if name != "full": env["ABLATE"] = name
    print("started", name, flush=True)
    return name, subprocess.Popen([sys.executable, ENG], env=env, stdout=open(os.path.join(A, "logs", name + ".log"), "w"), stderr=subprocess.STDOUT)
def wait(jobs):
    bad = [n for n, p in (j for j in jobs if j) if p.wait() != 0]
    for n, p in (j for j in jobs if j): print("finished %s (exit %d)" % (n, p.returncode), flush=True)
    if bad: sys.exit("run failed: " + ", ".join(bad))
wait([start("full", {"DUMP_EXTRA": "1"})])
if subprocess.run([sys.executable, os.path.join(HERE, "verify_full_run.py")]).returncode != 0: sys.exit("full engine not reproduced: ablations NOT run")
for i in range(0, len(INPUTS), PAR): wait([start(k, {}) for k in INPUTS[i:i + PAR]])
print("all ablations finished")
