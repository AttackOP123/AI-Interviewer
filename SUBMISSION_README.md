# AI Interviewer (rule-based, standard library only)

- `my_system.py` – the class `MyCopilot` with the seven methods (notebook or `--class my_system.py:MyCopilot`).
- `serve.py` + `Dockerfile` – Docker form (JSON lines on standard input and output).
- `aiint/` – the system (see `docs/SYSTEM_REFERENCE.md`).
- `tests/` – unit tests, persona simulation, ranking test. Results in `docs/TEST_RESULTS.md`.

Run the harness:

    python3 -m harness run --class my_system.py:MyCopilot --script my_script.json --candidate candidates/candidate_01

No model, no GPU, no network. Python 3.9 or newer and `git` are the only requirements.
