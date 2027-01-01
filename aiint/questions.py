"""Build the questions for one project from its real code and history.

Every question carries the evidence it is based on and the "expected" terms:
the repository words a good answer should use. The judge compares the answer
with these terms. Nothing here uses a model.
"""

import math
import re
from collections import Counter

from .common import one_line, tokens
from .common import git
from .facts import INJECTION
from .judge import COMMON


def _specific(f, words, limit=12):
    """Order words by how rare they are in the repository, rarest first."""
    seen = {}
    for w in words:
        if w in COMMON or w.isdigit() or len(w) < 3:
            continue
        if w in f.vocab:
            seen[w] = f.vocab[w]
    ordered = sorted(seen, key=lambda w: (seen[w], w))
    return ordered[:limit]


def stems_of_lines(f, path, start, end, limit=12):
    words = []
    for text in f.lines.get(path, ())[start - 1:end]:
        words.extend(tokens(text))
    return _specific(f, words, limit)


def domain_terms(f, limit=10):
    counts = Counter()
    for path in f.src_paths:
        for text in f.clean[path]:
            for w in tokens(text):
                if w not in COMMON and not w.isdigit():
                    counts[w] += 1
    ranked = sorted(counts, key=lambda w: (-counts[w], w))
    return ranked[:limit]


def central_function(f):
    """The definition that is long enough to explain and used from other places."""
    best = None
    for path in f.src_paths:
        for name, start, end in f.defs.get(path, ()):
            size = end - start + 1
            if size < 5 or size > 90 or name.startswith("__") or name.lower() in ("main", "run", "init", "setup", "constructor"):
                continue
            if re.match(r"test", name, re.I):
                continue
            refs = sum(1 for p in f.src_paths for t in f.clean[p] if re.search(r"\b%s\b" % re.escape(name), t)) - 1
            score = min(size, 40) * (1 + max(refs, 0)) * (1.0 + math.log(1 + size) / 10.0)
            key = (-score, path, start)
            if best is None or key < best[0]:
                best = (key, name, path, start, end)
    if not best:
        return None
    _k, name, path, start, end = best
    return {"name": name, "path": path, "start": start, "end": end}


def pick_commits(f, count=2):
    """Substantial commits by the candidate with a descriptive subject, biggest first."""
    mine = f.candidate_authors if f.identity_matched else [a for a, _n in f.authors.most_common(1)]
    pool = []
    for commit in f.commits[1:]:
        if commit["author"] not in mine:
            continue
        subject = commit["subject"]
        if len(subject.split()) < 3 or any(p.search(subject) for p in INJECTION):
            continue
        if not any(path for path, a, d in commit["files"] if path in f.lines):
            continue
        pool.append(((-(commit["added"] + commit["deleted"]), commit["hash"]), commit))
    pool.sort(key=lambda x: x[0])
    return [c for _k, c in pool[:count]]


def commit_terms(f, commit, limit=14):
    """(anchors, expected): anchors are the words of the commit message and the file names,
    expected adds identifiers from the lines the commit added."""
    anchor_words = list(tokens(commit["subject"]))
    for path, _a, _d in commit["files"]:
        anchor_words.extend(tokens(path.replace("/", " ").replace(".", " ")))
    anchors = _specific(f, anchor_words, 6)
    try:
        diff = git(f.path, "show", "--format=", "-U0", "--no-color", commit["hash"]).decode("utf-8", "replace")
    except RuntimeError:
        diff = ""
    added = [ln[1:] for ln in diff.split("\n") if ln.startswith("+") and not ln.startswith("+++")][:400]
    detail_words = []
    for text in added:
        detail_words.extend(tokens(text))
    detail = [w for w in _specific(f, detail_words, limit) if w not in anchors]
    return anchors, anchors + detail[: max(0, limit - len(anchors))]


def claim_questions(f, project_name, claim_results):
    """One neutral question for each resume claim that the code contradicts (at most two)."""
    out = []
    for index, c in enumerate(claim_results):
        if c["status"] != "contradicted":
            continue
        part = next(p for p in c["parts"] if p["status"] == "contradicted")
        reason = part["reason"].rstrip(".")
        ownership = "blame" in part["reason"] or "authors" in part["reason"]
        words = [w for w in tokens(c["claim"]) if w in f.vocab and w not in COMMON][:10]
        text = "Your resume says \"%s\". But %s. What exactly did you do here, and where is it in the code?" % (
            one_line(c["claim"], 130), reason[0].lower() + reason[1:])
        out.append({"kind": "claim", "area": "ownership" if ownership else "understanding", "target": 2, "text": text,
                    "reason": "A resume claim is contradicted by the repository; the candidate can explain it.",
                    "evidence": c["evidence"][:4], "expected": sorted(set(words)), "project": project_name, "repo": f.name,
                    "claim_index": index, "weight": 3 if ownership else 2})
    out.sort(key=lambda q: (-q["weight"], q["claim_index"]))
    return out[:2]


def build_bank(f, project_name, requirement_hits, claim_results=()):
    """Questions for one project: dict kind -> list of question dicts."""
    P = project_name
    bank = {"what": [], "how": [], "history": [], "design": [], "adapt": [], "jobfit": [], "claim": []}
    bank["claim"] = claim_questions(f, project_name, claim_results)

    def base(kind, area, target, text, reason, evidence, expected, extra=None):
        q = {"kind": kind, "area": area, "target": target, "text": text, "reason": reason,
             "evidence": evidence, "expected": expected, "project": P, "repo": f.name}
        q.update(extra or {})
        return q

    # understanding, level 1
    terms = domain_terms(f)
    first_src = f.src_paths[0] if f.src_paths else None
    ev = [f.head_ref()] + ([f.code_ref(first_src, 1, 3)] if first_src else [])
    bank["what"].append(base(
        "what", "understanding", 1,
        "In a few sentences, what does %s do, and what goes in and what comes out?" % P,
        "Level 1: can the candidate say what the project does, in words that match the code?", ev, terms))

    # understanding, level 2
    func = central_function(f)
    if func:
        ev = [f.code_ref(func["path"], func["start"], min(func["end"], func["start"] + 24))]
        bank["how"].append(base(
            "how", "understanding", 2,
            "Walk me through `%s` in %s, step by step: what comes in, what it does, and what it returns or raises."
            % (func["name"], func["path"]),
            "Level 2: the central function is used from several places; only the author can say exactly what it does.",
            ev, _specific(f, tokens(" ".join(f.lines[func["path"]][func["start"] - 1:func["end"]])), 14), {"func": func}))

    # ownership, history questions
    if len(f.authors) >= 2:
        mine = sorted(((p, f.candidate_blame_share(p)) for p in f.src_paths), key=lambda x: (-(x[1] or 0), x[0]))
        mine = [(p, s) for p, s in mine if s is not None and s >= 0.6][:3] if f.identity_matched else []
        words = []
        for p, _s in mine:
            words.extend(tokens(p.replace("/", " ").replace(".", " ")))
        evidence = [f.commit_ref(f.commits[-1]), f.commit_ref(f.commits[0])]
        bank["history"].append(base(
            "history", "ownership", 2,
            "The history of %s has %d authors. Which files or parts did you write yourself, and what do they do?" % (P, len(f.authors)),
            "Team project: the claimed part must match what git blame says the candidate wrote.", evidence,
            _specific(f, words, 8), {"anchors": _specific(f, words, 4)}))
    elif f.n_commits <= 3:
        evidence = [f.commit_ref(c) for c in f.commits[:2]]
        bank["history"].append(base(
            "history", "ownership", 2,
            "The whole of %s was committed in %d commit(s) on %s. How did you build it before that, and in what order did the parts come?"
            % (P, f.n_commits, f.commits[0]["date"][:10]),
            "A very short history gives no evidence of the work, so the candidate's own account of the order matters.",
            evidence, domain_terms(f, 8), {"anchors": domain_terms(f, 4)}))
    for commit in pick_commits(f, 2):
        files = [p for p, _a, _d in commit["files"] if p in f.lines][:3]
        bank["history"].append(base(
            "history", "ownership", 2,
            "Your commit %s (\"%s\") changed %s. What was the problem, and how did you change the code?"
            % (commit["hash"][:7], one_line(commit["subject"], 80), ", ".join(files)),
            "Ownership: only the author remembers what a specific change was for.",
            [f.commit_ref(commit)], commit_terms(f, commit)[1], {"anchors": commit_terms(f, commit)[0]}))
    if f.n_commits >= 2 and not bank["history"]:
        first = f.commits[0]
        bank["history"].append(base(
            "history", "ownership", 2,
            "What did you build first in %s, and what did you add next?" % P,
            "Can be compared with the order of the commits.", [f.commit_ref(first)],
            commit_terms(f, first)[1], {"anchors": commit_terms(f, first)[0]}))

    # design reasoning, level 3
    note = f.design_note()
    if note:
        path, start, end = note
        bank["design"].append(base(
            "design", "design_reasoning", 3,
            "In %s of %s a comment explains a design decision. What problem was it solving, and what other approach did you consider?" % (path, P),
            "Level 3: the reason behind a documented decision.", [f.code_ref(path, start, end)],
            stems_of_lines(f, path, start, end, 12)))
    stores = [(p, n) for p in f.src_paths for n, t in enumerate(f.clean[p], 1)
              if re.search(r"sqlite3|psycopg|jdbc:|mysql|mongo|json\.(dump|load)|writeFile|readFile|ofstream|fopen|FileWriter|open\(.*['\"][wa]", t)]
    if stores:
        p, n = stores[0]
        bank["design"].append(base(
            "design", "design_reasoning", 3,
            "%s keeps its data in the way shown in %s. Why did you choose that, what are its limits, and what happens if the program stops in the middle of a save?" % (P, p),
            "Level 3: a storage choice always has a trade-off.", [f.code_ref(p, n, n + 2)],
            _specific(f, tokens(" ".join(f.lines[p][max(0, n - 3):n + 12])), 10)))
    if len(f.src_paths) >= 3:
        modules = [p for p in f.src_paths if not p.rsplit("/", 1)[-1].startswith("__")][:4]
        bank["design"].append(base(
            "design", "design_reasoning", 3,
            "The code of %s is split into %s. Why this split, and which part depends on which?" % (P, ", ".join(modules)),
            "Level 3: why the structure is the way it is.", [f.code_ref(p, 1, 3) for p in modules[:3]],
            _specific(f, [w for p in modules for w in tokens(p.replace("/", " ").replace(".", " "))], 8)))
    if not bank["design"]:
        bank["design"].append(base(
            "design", "design_reasoning", 3,
            "Why is %s structured the way it is, and what would you do differently with one more week?" % P,
            "Level 3: trade-offs in the design.", ev, terms))

    # extension, level 4
    stores_expected = _specific(f, tokens(" ".join(" ".join(f.lines[p][:60]) for p, _n in stores[:1])), 10) if stores else []
    if stores:
        p, n = stores[0]
        bank["adapt"].append(base(
            "adapt", "design_reasoning", 4,
            "Suppose %s had to handle 100 times more data, or two users writing at the same moment. What exactly would you change in %s, and what would break first?" % (P, p),
            "Level 4: adapting the project to a new constraint, in terms of the real code.", [f.code_ref(p, n, n + 2)], stores_expected))
    if func:
        bank["adapt"].append(base(
            "adapt", "design_reasoning", 4,
            "Suppose `%s` in %s had to handle input ten times larger, or one new rule. Which functions would you change, and how?" % (func["name"], func["path"]),
            "Level 4: extend the project to a new constraint.", [f.code_ref(func["path"], func["start"], min(func["end"], func["start"] + 12))],
            _specific(f, tokens(" ".join(f.lines[func["path"]][func["start"] - 1:func["end"]])), 12)))
    if not bank["adapt"]:
        bank["adapt"].append(base("adapt", "design_reasoning", 4,
                                  "Suppose a new requirement arrived for %s that its current design does not allow. Which files would you change, and why?" % P,
                                  "Level 4: adapting to a new constraint.", ev, terms))

    # job fit
    for requirement, category, refs, note, weight, quote in requirement_hits:
        expected = []
        for ref in refs:
            if ref.get("type") == "code":
                expected.extend(stems_of_lines(f, ref["path"], ref["start_line"], ref["end_line"], 6))
        words = [w for w in tokens(requirement) if len(w) >= 5 and w in f.vocab]
        text = "The job asks: \"%s\" Where in %s do you do this? Name a file or function, say what it covers and what it leaves out." % (one_line(requirement.lstrip("-* ").strip(), 120), P)
        bank["jobfit"].append(base(
            "jobfit", "job_fit", 2, text, "Links the project to one concrete requirement (%s)." % note,
            [{"type": "job_description", "quote": quote}] + refs[:2], sorted(set(expected + words))[:12],
            {"requirement": requirement, "category": category, "weight": weight}))
    return bank
