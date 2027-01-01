"""Interview all six sample candidates for the shared job description, then rank them (twice)."""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import simulate as S  # noqa: E402

out = sys.argv[1]
job = os.path.join(ROOT, "ranking", "job_description.md")
plan = [("candidate_01", "honest_fluent"), ("candidate_02", "honest_fluent"), ("candidate_03", "honest_nervous"),
        ("candidate_04", "honest_fluent"), ("candidate_05", "vague"), ("candidate_06", "honest_fluent")]
runs = []
for cand, persona in plan:
    cdir = os.path.join(ROOT, "candidates", cand)
    turns = S.simulate(cdir, persona, "copilot", job)
    run_dir, code, _ = S.replay(cdir, persona, "copilot", turns, out, job)
    s = S.summarise(run_dir)
    print("%s %-14s verdict=%-12s own=%s und=%s des=%s job=%s exit=%d" % (cand, persona, s["verdict"], s["own"], s["und"], s["des"], s["job"], code))
    runs.append(run_dir)
results = []
for n in (1, 2):
    dest = os.path.join(out, "ranking%d" % n)
    done = subprocess.run([sys.executable, "-m", "harness", "rank", "--class", "my_system.py:MyCopilot", "--runs"] + runs + ["--out", dest],
                          cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    print("rank run %d exit code %d" % (n, done.returncode))
    results.append(json.load(open(os.path.join(dest, "ranking.json"))))
print("identical on both runs:", results[0] == results[1])
for i, row in enumerate(results[0]["ranking"], 1):
    print(i, row["candidate"], "-", row["reason"])
