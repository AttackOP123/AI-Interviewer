"""From facts, claim results and judged answers to verdicts, levels and heuristics.

Rules in one place so that they can be read, justified and tested:

- A project verdict is Author only with enough support from the interview and
  the history together. Not Author needs false statements in the interview
  (things the repository contradicts, not just thin or brief answers) AND an
  independent anomaly in the repository. Anything else is Inconclusive.
- A skill level needs evidence. One answer alone never gives more than level 2.
"""

# Heuristic constants, all reported in the final report.
AUTHOR_SUPPORT_NEEDED = 3
BULK_SHARE = 0.80
BULK_COMMITS = 3
NOT_AUTHOR_FAILED_TURNS = 3
HARD_PROBLEM_TURNS = 2
SINGLE_ANSWER_LEVEL_CAP = 2
CANDIDATE_SHARE_OK = 0.60


def aggregate_level(levels):
    """Level of a skill from the levels of the answers that cover it (see module doc)."""
    if not levels:
        return None
    ordered = sorted(levels, reverse=True)
    if ordered[0] <= 0:
        return None
    if len(ordered) == 1:
        return min(ordered[0], SINGLE_ANSWER_LEVEL_CAP)
    return max(1, ordered[1])


def project_flags(facts):
    """Independent anomalies in the repository itself. Each is a soft signal, never proof."""
    flags = []
    if facts.n_commits <= BULK_COMMITS and facts.largest_commit_share >= BULK_SHARE and facts.total_added >= 150:
        flags.append("bulk")
    if facts.n_commits >= 1 and not facts.identity_matched:
        flags.append("identity")
    return flags


def assess_project(project, turns):
    """Verdict, evidence and reasons for one project.

    turns: judged turns attributed to this project: dicts with kind, level, target, judge.
    """
    facts = project["facts"]
    reasons = []
    support = 0
    evidence = []
    judged = [t for t in turns if t["kind"] in ("what", "how", "history", "design", "adapt", "jobfit", "claim")]
    strong = [t for t in judged if t["level"] >= 2]
    weak = [t for t in judged if t["level"] == 1]
    failed = [t for t in judged if t["level"] == 0 and t["kind"] in ("what", "how", "history", "claim")]
    hard = [t for t in judged if t["judge"]["blame_problems"] or t["judge"]["tech_problems"] or len(t["judge"]["missing_entities"]) >= 2]
    support += 2 * len(strong[:3]) + len(weak[:2]) - len(failed) - 2 * len(hard)
    if strong:
        reasons.append("%d answer(s) reached level 2 or more on this project" % len(strong))
    if failed:
        reasons.append("%d answer(s) on what, how or history had no content from the code" % len(failed))
    if hard:
        reasons.append("%d answer(s) said things the repository contradicts" % len(hard))
    flags = project_flags(facts)
    soft = len(flags)
    if facts.identity_matched and len(facts.authors) == 1 and facts.candidate_commit_share >= CANDIDATE_SHARE_OK:
        support += 1
        reasons.append("all commits are by an author whose name matches the resume")
    if len(facts.authors) >= 2:
        if facts.identity_matched and facts.candidate_added_share < 0.5:
            soft += 1
            reasons.append("team repository: the candidate wrote %.0f%% of added lines" % (100 * facts.candidate_added_share))
    claim_problems = [c for c in project["claim_results"] if c["status"] == "contradicted"]
    ownership_contradictions = [c for c in claim_problems if any("blame" in p["reason"] or "authors" in p["reason"] for p in c["parts"])]
    if ownership_contradictions:
        soft += 1
        reasons.append("%d claim(s) about authorship are contradicted by git blame" % len(ownership_contradictions))
    timeline = [c for c in claim_problems if any("history spans" in p["reason"] for p in c["parts"])]
    if timeline or project.get("timeline_flag"):
        soft += 1
        reasons.append("the history is much shorter than the resume says")
    if "bulk" in flags:
        reasons.append("almost the whole project is in one or two commits")
    if "identity" in flags:
        reasons.append("no commit author name matches the resume name")
    needed = AUTHOR_SUPPORT_NEEDED + soft
    verdict = "Inconclusive"
    own_strong = any(t["kind"] in ("history", "claim") and t["level"] >= 2 for t in judged)
    history_doubt = ("bulk" in flags or bool(timeline) or bool(project.get("timeline_flag")))
    if history_doubt and not own_strong:
        reasons.append("the history raises doubt, and no answer about the history or a resume claim reached level 2")
    if (len(judged) >= 2 and support >= needed and not hard and len(strong) >= 1 and not ownership_contradictions
            and not (history_doubt and not own_strong)):
        verdict = "Author"
    elif len(hard) >= HARD_PROBLEM_TURNS and soft >= 1:
        verdict = "Not Author"
    for t in strong[:2] + weak[:1] + failed[:1] + hard[:1]:
        for ref in t["evidence"]:
            evidence.append(ref)
    evidence.append(facts.head_ref())
    if ownership_contradictions:
        evidence.extend(ownership_contradictions[0]["evidence"][1:3])
    seen = set()
    out = []
    for ref in evidence:
        key = repr(sorted(ref.items()))
        if key not in seen:
            seen.add(key)
            out.append(ref)
    return {"verdict": verdict, "evidence": out[:8], "support": support, "needed": needed, "soft": soft,
            "flags": flags, "reasons": reasons, "judged": len(judged), "hard": len(hard), "failed": len(failed)}


def overall_verdict(assessments):
    if not assessments:
        return "Inconclusive"
    verdicts = [a["verdict"] for a in assessments]
    if "Not Author" in verdicts:
        return "Not Author"
    if all(v == "Author" for v in verdicts):
        return "Author"
    return "Inconclusive"
