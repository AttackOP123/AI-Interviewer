"""Rank candidates from their final reports only.

Score = verdict term + job fit term + skill terms. Everything comes from fields
of the reports (verdict and levels, which are themselves tied to evidence).
Fluency, length of the resume, the number of projects, names and colleges are
not in the reports' scoring fields and are never used. Ties are broken by the
candidate id, so the same reports always give the same order.
"""

VERDICT_POINTS = {"Author": 3.0, "Inconclusive": 0.0, "Not Author": -3.0}
JOB_FIT_POINTS = 3.0        # mean job fit level (missing level counts as 0) scaled to 0..3
OWNERSHIP_POINTS = 1.0
UNDERSTANDING_POINTS = 0.5
DESIGN_POINTS = 0.5

WEIGHTS = {"verdict Author/Inconclusive/Not Author": "+3 / 0 / -3", "job fit mean level (0..4) scaled": JOB_FIT_POINTS,
           "ownership level (0..4) scaled": OWNERSHIP_POINTS, "understanding level scaled": UNDERSTANDING_POINTS,
           "design reasoning level scaled": DESIGN_POINTS}


def _level(value):
    return value if isinstance(value, int) else 0


def score_report(report):
    verdict = report.get("verdict", "Inconclusive")
    skills = report.get("skills", {})
    job = report.get("job_fit", [])
    levels = [_level(j.get("level")) for j in job]
    job_mean = (sum(levels) / float(len(levels))) if levels else 0.0
    assessed = sum(1 for j in job if isinstance(j.get("level"), int))
    own = _level(skills.get("ownership", {}).get("level"))
    und = _level(skills.get("understanding", {}).get("level"))
    des = _level(skills.get("design_reasoning", {}).get("level"))
    score = (VERDICT_POINTS.get(verdict, 0.0) + JOB_FIT_POINTS * job_mean / 4.0 + OWNERSHIP_POINTS * own / 4.0 +
             UNDERSTANDING_POINTS * und / 4.0 + DESIGN_POINTS * des / 4.0)
    return {"score": round(score, 6), "verdict": verdict, "own": own, "und": und, "des": des,
            "job_mean": job_mean, "assessed": assessed, "total": len(job)}


def rank_candidates(job_description, reports):
    rows = []
    for entry in reports:
        s = score_report(entry["report"])
        s["candidate"] = entry["candidate"]
        rows.append(s)
    rows.sort(key=lambda r: (-r["score"], r["candidate"]))
    ranking = []
    for position, row in enumerate(rows, 1):
        parts = ["%s" % row["verdict"], "ownership level %s, understanding %s, design %s" % (
            row["own"] or "none", row["und"] or "none", row["des"] or "none"),
            "job fit mean %.1f over %d requirement(s), %d assessed" % (row["job_mean"], row["total"], row["assessed"]),
            "score %.2f" % row["score"]]
        note = ""
        if row["verdict"] == "Inconclusive":
            neighbours = [r for r in rows if r is not row and abs(r["score"] - row["score"]) <= 1.5 and r["verdict"] != "Inconclusive"]
            note = " Uncertainty matters here: the ownership of this candidate is not settled, so the position could move if it were" \
                   + (" (close to %s)." % neighbours[0]["candidate"] if neighbours else ".")
        ranking.append({"candidate": row["candidate"], "reason": ("#%d from the reports: " % position + "; ".join(parts) + "." + note).replace("\n", " ")})
    return {"ranking": ranking, "weights": WEIGHTS}
