# AI Interviewer (Rule-Based, Standard Library Only)

A deterministic, rule-based AI interviewing and candidate evaluation system built using **only the Python standard library**—with **no LLM, no GPU, and no network access**. It inspects candidate repositories via `git`, verifies resume claims against committed code, conducts structured adaptive interviews (in both `copilot` and `ai_only` modes), and ranks candidates reproducibly from their final reports.

## Key Properties

* **Zero External Dependencies:** Requires only **Python 3.9+** and `git`.
* **100% Deterministic & Reproducible:** No randomness, no wall-clock dependence, and sorted sets throughout; verified identical across repeated `harness repro` and `harness rank` runs.
* **Fast & Lightweight:** Preparation (`start`) averages **0.18 s** (max 0.27 s), turn judging (`record`) averages **2.7 ms**, peak memory is **14 MB RSS**, and **0 MB VRAM**.
* **Prompt-Injection Resistant:** Text addressed to an AI or automated reviewer (in READMEs, comments, commit messages, or candidate answers) is detected, reported, stripped before judging, and has zero effect on verdicts or scores.

## Repository Structure

```text
starter-kit/
├── my_system.py                # MyCopilot class exposing the 7 harness methods
├── serve.py                    # Docker JSON-lines stdio server entry point
├── Dockerfile                  # Container build specification
├── go.py                       # Quick local runner script
├── my_script.json              # Sample interview script
├── SUBMISSION_README.md        # Concise submission overview
├── aiint/                      # Core rule-based interviewing package
│   ├── __init__.py             # Package metadata
│   ├── common.py               # Git/file helpers, resume & JD parsing, stemming/tokenizing
│   ├── facts.py                # RepoFacts: history, git blame, definitions, tests, imports, injection detection
│   ├── claims.py               # Clause-level resume claim verification against code/config
│   ├── jobfit.py               # Job requirement categorization, weighting, and code detectors
│   ├── questions.py            # Evidence-backed question bank builder & expected term extraction
│   ├── judge.py                # Style-agnostic answer scoring, sanitization, and contradiction checks
│   ├── assess.py               # Project verdicts (Author / Not Author / Inconclusive) & skill levels
│   ├── engine.py               # Interview state machine implementing the 7 harness methods
│   └── rank.py                 # Deterministic report-only candidate ranking
├── tests/                      # Automated verification & synthetic persona suite
│   ├── test_units.py           # 22 unit tests covering claims, judging, system rules, and ranking
│   ├── simulate.py             # 66 synthetic persona interviews replayed through the harness
│   └── rank_test.py            # Multi-candidate interview and reproducibility ranking test
└── docs/                       # Reference documentation
    ├── SYSTEM_REFERENCE.md     # Module map, rules, and heuristic constants
    └── TEST_RESULTS.md         # Recorded unit, persona, ranking, repro, and latency results
```

## Quick Start

### Prerequisites

* Python 3.9 or newer
* `git`

### Running with the Harness

Run a single candidate interview through the evaluation harness:

```bash
python3 -m harness run --class my_system.py:MyCopilot --script my_script.json --candidate candidates/candidate_01
```

Or use the quick-start helper (`go.py`):

```bash
python3 go.py candidate_01 copilot
python3 go.py candidate_01 ai_only
```

### Running with Docker (`serve.py`)

`serve.py` reads one JSON-lines request per line from `stdin` (supporting `start`, `suggest`, `asked`, `record`, `notes`, `report`, and `rank`) and writes one JSON-lines reply to `stdout`:

```bash
docker build -t ai-interviewer .
docker run -i ai-interviewer
```

## Testing & Reproduction

First, clone the sample candidate repository bundles into `/tmp/repos` (required by the test suite):

```bash
for c in 1 2 3 4 5 6; do
  for b in candidates/candidate_0$c/repos/*.bundle; do
    git clone -q "$b" "/tmp/repos/$(basename "$b" .bundle)"
  done
done
```

Then run the full verification suite:

```bash
# 22 unit tests (passes in ~1.7s)
python3 -m unittest discover -s tests -p "test_units.py" -v

# 66 synthetic persona interviews through the real harness
python3 tests/simulate.py runs_sim

# 6 candidate interviews + deterministic ranking (run twice)
python3 tests/rank_test.py runs_rank

# Exact reproducibility check
python3 -m harness repro --class my_system.py:MyCopilot --candidate candidates/candidate_03 --script <script>.json --mode copilot
```

## Documentation

* **[Research.md](./Research.md):** Problem framing, design principles, heuristic calibration, empirical test results, and known limitations.
* **[solution.md](./solution.md):** End-to-end architecture, module-by-module design, scoring formulas, and data flow.
* **[docs/SYSTEM_REFERENCE.md](./docs/SYSTEM_REFERENCE.md):** Low-level rule and constant reference.
* **[docs/TEST_RESULTS.md](./docs/TEST_RESULTS.md):** Full benchmark tables and persona outcomes.