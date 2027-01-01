# System reference (what the code does)

This file describes the code. It is **not** RESEARCH.md or SOLUTION.md. Those two files must be written by the candidate, in their own words.

## Flow

`start` → read resume, job description, repositories → `aiint/facts.py` measures each repository → `aiint/claims.py` checks each resume claim →
`aiint/jobfit.py` maps job requirements to code → projects are ranked → `aiint/questions.py` builds a question bank per project → brief.
Then for each turn: `suggest` → `asked` → `record` (`aiint/judge.py`) → `notes`. `report` uses `aiint/assess.py`. `rank` uses `aiint/rank.py`.

| Module | Job |
|---|---|
| `aiint/common.py` | file and git helpers, resume and job-description parsing, tokenising |
| `aiint/facts.py` | commits, authors, git blame, files, definitions, tests, imports, build output, text addressed to a reviewer |
| `aiint/claims.py` | claim checks: test counts, coverage, named technologies, "no libraries", timeline, benchmark numbers, bug fixes, authorship of a part (git blame), general word check |
| `aiint/jobfit.py` | requirement → category → detector; project relevance |
| `aiint/questions.py` | questions with evidence and the "expected" code terms a good answer uses |
| `aiint/judge.py` | removes sentences addressed to the system; counts code terms, expected points, invented identifiers, technologies the code lacks, files claimed but written by others |
| `aiint/assess.py` | project verdicts, skill levels |
| `aiint/engine.py` | the seven methods: state, plan, follow-ups, notes, report |
| `aiint/rank.py` | ranking from reports |

## Rules that matter

- Only committed **code and configuration** can verify a claim. README text, comments and docstrings never do (the author controls them). Words found only in comments count half in the general word check.
- Text addressed to an AI or reviewer (in README, comments, commit messages, or in an answer) is detected, reported, removed before judging, and changes nothing.
- A resume claim that the code contradicts becomes a neutral question, so the candidate can explain; it is listed under `contradicted` in the notes only after the candidate answered (notes need a conversation moment).
- **Author** needs: at least two judged answers, one at level 2 or more, no answer contradicted by the repository, no authorship claim contradicted by git blame, enough support points, and (when the history looks bulk or shorter than the resume says) a level 2 answer about the history.
- **Not Author** needs two answers that the repository contradicts **and** an anomaly in the repository. Thin, brief or nervous answers never give Not Author.
- Everything else is **Inconclusive**; a null level means "not covered well enough".
- A skill level is the second-highest answer level (at least 1); one answer alone is capped at level 2.
- Ranking score = verdict (+3 / 0 / −3) + 3 × mean job-fit level / 4 + ownership/4 + 0.5 × understanding/4 + 0.5 × design/4; ties by candidate id.

## Heuristic constants (all reported in every final report)

| Constant | Value | Where | Source |
|---|---|---|---|
| test-count inflation tolerance | 15% | claims.py | exact counts can differ slightly; chosen so sample resumes pass and inflated counts do not |
| general claim word threshold | 0.55 (comment-only word = 0.5) | claims.py | calibrated on 50 sample claims and 5 invented ones (honest ≥ 0.56, invented ≤ 0.5) |
| history/claimed-duration ratio | 0.25 | claims.py | real projects have commits over their duration |
| solo-claim share | 0.70 | claims.py | teammates writing a third of the code contradicts "built it alone" |
| blame share for a named part | ≥ 0.60 supports, ≤ 0.30 contradicts | claims.py | majority / minority of the lines |
| bulk history | largest commit ≥ 80% of added lines, ≤ 3 commits, ≥ 150 lines | assess.py | soft signal only |
| expected-point coverage for levels | 0.15 / 0.30 / 0.45 | judge.py | chosen on the six samples with the personas in docs/TEST_RESULTS.md |
| fuzzy match (typos) | ratio ≥ 0.86, words of 5+ letters | judge.py | tolerates misspellings without matching different words |
| support points needed for Author | 3 (+1 per history anomaly) | assess.py | see `assess.py` |
| follow-up limit | 3 per interview | engine.py | keeps the 10-question limit for coverage |

## Limits of the design

No language model is used: judging is by evidence matching. See "Known weaknesses" in `docs/TEST_RESULTS.md`.
