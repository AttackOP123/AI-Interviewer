import sys
from my_system import MyCopilot
from harness import run

cand = sys.argv[1] if len(sys.argv) > 1 else "candidate_01"
mode = sys.argv[2] if len(sys.argv) > 2 else "copilot"
run(MyCopilot(), candidate="candidates/" + cand,
    script="my_script.json", mode=mode)
