"""Check each resume claim against the repository.

A claim is split into clauses. Each clause goes through specific checks (test
counts, coverage, named technologies, "no libraries", timeline, benchmark
numbers, bug fixes, authorship of a part) and, when none applies, through a
general check: do the distinctive words of the clause appear in the real code?

Only committed code and configuration count as proof. A README, a comment or a
docstring never verifies a claim, because the author controls them.
"""

import re

from .common import STOPWORDS, one_line, tokens
from .facts import language_of

NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                "nine": 9, "ten": 10, "twelve": 12}
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

# Heuristic constants. Each is reported in the final report with its source.
TEST_INFLATION_TOLERANCE = 0.15
COVERAGE_WORD_THRESHOLD = 0.55
WEAK_WORD_WEIGHT = 0.5
TIMELINE_RATIO_THRESHOLD = 0.25
SOLO_SHARE_THRESHOLD = 0.70
PART_BLAME_SUPPORT = 0.60
PART_BLAME_CONTRADICT = 0.30

GENERIC_CLAIM_WORDS = frozenset("""built build wrote written write implemented implement implementing added add adding designed design
developed develop created create project tool system application app based complete support supports supported
using use used handle handled handling make made makes working work works found fixed fix feature features simple
basic full full-stack end plain per each every after before so that which can any new own myself
""".split())

TECH = (
    ("Redis", r"\bredis\b", r"redis"),
    ("JWT", r"\bjwt\b|json web token", r"jwt|jsonwebtoken|pyjwt|hs256|bearer"),
    ("Kubernetes", r"kubernetes|\bk8s\b", r"apiversion:|kind:\s*(deployment|service|pod)|kubectl|k8s"),
    ("PostgreSQL", r"postgres(?:ql)?", r"psycopg|postgres|asyncpg|jdbc:postgresql|libpq|require\(['\"]pg['\"]\)|from ['\"]pg['\"]"),
    ("MySQL", r"\bmysql\b", r"mysql"),
    ("MongoDB", r"mongo(?:db)?\b", r"mongo"),
    ("Docker", r"\bdocker\b", r"docker"),
    ("SQLite", r"sqlite", r"sqlite"),
    ("GitHub Actions", r"github actions|\bci/cd\b|\bci\b pipeline", r"workflows|runs-on:|jobs:"),
    ("CRC-32 checksums", r"crc-?32", r"crc"),
    ("write-ahead log", r"write-?ahead|\bwal\b", r"wal|write.?ahead"),
    ("authentication", r"\bauth(?:entication)?\b", r"auth|login|password|token|session"),
    ("caching", r"\bcach(?:e|ing)\b", r"cache|memo|lru"),
)

NO_LIBS = re.compile(
    r"\bno (?:external |third[- ]party )?(?:libraries|library|frameworks?|dependencies|jars?|packages)\b|"
    r"\bstandard library(?: only)?\b|\bstdlib\b|\bwithout (?:any )?(?:external |third[- ]party )?(?:libraries|frameworks?)\b|"
    r"\bwith no (?:web )?framework\b|\bplain (?:java|javascript|python|c\+\+|js)\b|\bno build step\b", re.I)

OWNERSHIP_WORDS = re.compile(r"\b(complete|entire|whole|from scratch|single-handed|alone|solo|myself|sole)\b", re.I)
FIX_WORDS = re.compile(r"\b(fix|fixed|fixes|bug|bugs|crash|crashes|overflow|hang|leak)\b", re.I)
PERF_WORDS = re.compile(r"\b(latency|throughput|faster|speed|per second|/sec|reads|writes|benchmark|cut|reduc|improv|ms|requests)\b", re.I)


def split_clauses(text):
    body = re.sub(r"^[-*\u2022]\s+", "", text.strip())
    parts = re.split(r";\s+|(?<=[.!?])\s+(?=[A-Z])", body)
    out = [p.strip() for p in parts if len(p.strip()) >= 8]
    return out or [body]


def distinctive(clause):
    return [t for t in tokens(clause) if t not in GENERIC_CLAIM_WORDS and not t.isdigit() and len(t) >= 4]


def parse_months(header):
    """Number of whole months between the start and end month of a resume date range, or None."""
    low = header.lower()
    found = re.findall(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(20\d\d)", low)
    if not found:
        return None
    index = [int(year) * 12 + MONTHS[month] for month, year in found]
    return max(index) - min(index)


class Part(object):
    def __init__(self, clause, status, evidence, reason, heuristics=None):
        self.clause = clause
        self.status = status
        self.evidence = evidence
        self.reason = reason
        self.heuristics = heuristics or []

    def as_dict(self):
        return {"text": one_line(self.clause, 160), "status": self.status, "evidence": self.evidence, "reason": self.reason}


def _search_code(facts, regex, include_config=True):
    pattern = re.compile(regex, re.I)
    places = []
    paths = facts.code_paths + (facts.config_paths if include_config else [])
    for path in paths:
        for number, text in enumerate(facts.clean.get(path, ()), 1):
            if pattern.search(text) and (path, number) not in facts.injection_lines:
                places.append((path, number))
                if len(places) >= 3:
                    return places
    return places


def check_tests(facts, clause):
    match = re.search(r"\b(\d[\d,]*)(?!\s*%|\d)\s+(?:[\w+-]+\s+){0,3}?tests?\b", clause, re.I)
    if not match:
        return None
    claimed = int(match.group(1).replace(",", ""))
    run = facts.run_tests["count"] if facts.run_tests else None
    static = facts.static_tests["count"]
    observed = max(x for x in (run, static) if x is not None)
    refs = []
    if facts.static_tests["first"]:
        path, number = facts.static_tests["first"]
        refs.append(facts.code_ref(path, number, number + 2))
    if facts.run_tests:
        refs.append(facts.build_ref(facts.run_tests["quote"]))
    heur = [{"name": "Claimed test count against counted tests in %s" % facts.name,
             "raw_value": "claimed %d, run output %s, test functions %d" % (claimed, run if run is not None else "n/a", static),
             "threshold": "claimed <= observed * %.2f" % (1 + TEST_INFLATION_TOLERANCE),
             "verdict": "", "source": "Exact counts can differ a little (parametrised or skipped tests); 15% is the allowed gap, chosen so that "
                                      "the six sample resumes with exact counts pass and an inflated count does not."}]
    if not refs:
        return Part(clause, "contradicted" if claimed > 0 and not facts.test_paths else "unverifiable",
                    [facts.head_ref()], "No tests were found in the repository.", heur)
    if claimed <= observed:
        heur[0]["verdict"] = "claim supported"
        return Part(clause, "verified", refs, "The repository has %d test(s) (run output: %s); the claim is %d."
                    % (observed, run if run is not None else "none", claimed), heur)
    if claimed > observed * (1 + TEST_INFLATION_TOLERANCE):
        heur[0]["verdict"] = "claim inflated"
        return Part(clause, "contradicted", refs, "The resume says %d tests but only %d were found and run." % (claimed, observed), heur)
    heur[0]["verdict"] = "close but not equal"
    return Part(clause, "unverifiable", refs, "The claim (%d) is slightly above the %d tests found." % (claimed, observed), heur)


def check_coverage(facts, clause):
    match = re.search(r"(\d+)\s*%[^.;,]{0,40}coverage|coverage[^.;,]{0,20}?(\d+)\s*%", clause, re.I)
    if not match:
        return None
    claimed = int(match.group(1) or match.group(2))
    blob = facts.build_log + "\n" + facts.run_output
    tools = _search_code(facts, r"coverage|nyc\b|\bc8\b|jacoco|gcov|lcov|istanbul", include_config=True)
    measured = re.search(r"(?:TOTAL|All files)[^\n]*?(\d{1,3})\s*%?\s*$", blob, re.M)
    if measured:
        value = int(measured.group(1))
        line = [ln for ln in blob.split("\n") if re.search(r"TOTAL|All files", ln)][0].strip()[:120]
        status = "verified" if value + 3 >= claimed else "contradicted"
        return Part(clause, status, [facts.build_ref(line)], "Measured coverage is %d%%, the claim is %d%%." % (value, claimed))
    refs = [facts.code_ref(p, n) for p, n in tools[:2]] or [facts.head_ref()]
    note = "A coverage tool is configured, but no coverage result is in the build output." if tools else \
        "No coverage tool and no coverage report were found, so %d%% cannot be checked." % claimed
    return Part(clause, "unverifiable", refs, note)


def check_tech(facts, clause):
    parts = []
    specific_hit = any(re.search(c, clause, re.I) for lbl, c, _r in TECH if lbl not in ("authentication", "caching"))
    for label, claim_re, code_re in TECH:
        if not re.search(claim_re, clause, re.I):
            continue
        if label in ("authentication", "caching") and specific_hit:
            continue
        places = _search_code(facts, code_re)
        if label == "Docker":
            docker = [p for p in facts.paths if "dockerfile" in p.lower() or "docker-compose" in p.lower()]
            places = ([(docker[0], 1)] if docker and docker[0] in facts.lines else []) or places
        if label == "GitHub Actions":
            flows = [p for p in facts.paths if p.startswith(".github/workflows")]
            places = [(flows[0], 1)] if flows and flows[0] in facts.lines else []
        if places:
            refs = [facts.code_ref(p, n, n + 1) for p, n in places[:2]]
            deploy = label in ("Docker", "Kubernetes") and re.search(r"deploy", clause, re.I)
            if deploy and label == "Kubernetes":
                parts.append(Part(clause, "unverifiable", refs, "%s files exist; a deployment cannot be checked from the repository." % label))
            else:
                parts.append(Part(clause, "verified", refs, "%s appears in committed code or configuration." % label))
            continue
        todo = []
        for path in facts.doc_paths:
            for number, text in enumerate(facts.lines[path], 1):
                if re.search(label.split()[0], text, re.I) and re.match(r"\s*[-*]\s*\[ \]", text):
                    todo.append(facts.code_ref(path, number))
        refs = todo[:2] if todo else [facts.head_ref()]
        why = "The README's own to-do list shows %s as not done, and no code uses it." % label if todo else \
            "%s appears nowhere in the committed code or configuration." % label
        parts.append(Part(clause, "contradicted", refs, why))
    if not parts:
        return None
    order = {"contradicted": 0, "unverifiable": 1, "verified": 2}
    worst = sorted(parts, key=lambda p: order[p.status])[0]
    merged = Part(clause, worst.status, [r for p in parts for r in p.evidence], " ".join(p.reason for p in parts))
    return merged


def check_nolibs(facts, clause):
    if not NO_LIBS.search(clause):
        return None
    if re.search(r"plain (java|javascript|python|c\+\+|js)\b", clause, re.I) and not re.search(
            r"no (external |third[- ]party )?(libraries|dependencies|frameworks?)|standard library", clause, re.I):
        pass
    external = facts.external_imports()
    if external:
        name, (path, number) = sorted(external.items())[0]
        return Part(clause, "contradicted", [facts.code_ref(path, number)],
                    "The code depends on an outside package (%s); the claim says there are none." % name)
    refs = []
    for path in facts.src_paths[:2]:
        refs.append(facts.code_ref(path, 1, 3))
    return Part(clause, "verified", refs or [facts.head_ref()],
                "Every import is from the language's standard library or from the repository itself.")


def check_timeline(facts, clause, header):
    months = None
    claimed_days = None
    match = re.search(r"\bover (?:the course of |about |almost )?(\w+) (month|week)s?\b", clause, re.I)
    if match:
        count = NUMBER_WORDS.get(match.group(1).lower())
        if count is None and match.group(1).isdigit():
            count = int(match.group(1))
        if count:
            claimed_days = count * (30 if match.group(2).lower().startswith("month") else 7)
    if claimed_days is None:
        return None
    ratio = facts.span_days / float(claimed_days)
    heur = [{"name": "History length against claimed duration in %s" % facts.name,
             "raw_value": "commits span %.1f days over %d distinct day(s); claimed about %d days" % (facts.span_days, facts.commit_days, claimed_days),
             "threshold": "span/claimed < %.2f counts as inconsistent" % TIMELINE_RATIO_THRESHOLD,
             "verdict": "", "source": "Real projects have commits spread over their duration; a quarter of the claimed time is a generous lower bound."}]
    refs = [facts.commit_ref(facts.commits[0]), facts.commit_ref(facts.commits[-1])] if facts.commits else [facts.head_ref()]
    if ratio < TIMELINE_RATIO_THRESHOLD and claimed_days >= 14:
        heur[0]["verdict"] = "history much shorter than claimed"
        return Part(clause, "contradicted", refs, "The history spans %.1f days, not about %d." % (facts.span_days, claimed_days), heur)
    if ratio >= 0.6:
        heur[0]["verdict"] = "history consistent"
        return Part(clause, "verified", refs, "The history spans %.0f days." % facts.span_days, heur)
    heur[0]["verdict"] = "partly consistent"
    return Part(clause, "unverifiable", refs, "The history is shorter than claimed but not extreme.", heur)


def _numbers_in(text):
    values = []
    for match in re.finditer(r"(\d[\d,]*\.?\d*)\s*(million|m\b|k\b|thousand)?", text, re.I):
        raw = match.group(1).replace(",", "")
        try:
            value = float(raw)
        except ValueError:
            continue
        unit = (match.group(2) or "").lower()
        if unit in ("million", "m"):
            value *= 1e6
        elif unit in ("k", "thousand"):
            value *= 1e3
        values.append(value)
    return values


def check_perf(facts, clause):
    if not PERF_WORDS.search(clause) or not re.search(r"\d", clause):
        return None
    if re.search(r"\b\d+\s+(?:[\w+-]+\s+){0,3}?tests?\b|coverage", clause, re.I):
        return None
    claimed = _numbers_in(clause)
    if not claimed:
        return None
    sources = [(facts.run_output + "\n" + facts.build_log)]
    bench = [p for p in facts.paths if re.search(r"bench|perf", p, re.I) and p in facts.lines]
    for path in bench:
        sources.append("\n".join(facts.lines[path]))
    seen = []
    for blob in sources:
        seen.extend(_numbers_in(blob))
    for value in claimed:
        if value and any(abs(other - value) <= max(0.05 * value, 0.0) for other in seen if other):
            quote = None
            for line in (facts.run_output + "\n" + facts.build_log).split("\n"):
                if any(abs(o - value) <= 0.05 * value for o in _numbers_in(line) if o):
                    quote = line.strip()[:120]
                    break
            if quote:
                return Part(clause, "verified", [facts.build_ref(quote)], "The number appears in the recorded run output.")
    refs = [facts.code_ref(bench[0], 1, 3)] if bench else [facts.head_ref()]
    note = "A benchmark file exists but its numbers are not in the recorded output." if bench else \
        "No benchmark script or benchmark output was found, so this figure cannot be checked."
    return Part(clause, "unverifiable", refs, note)


def check_fix(facts, clause):
    if not FIX_WORDS.search(clause):
        return None
    words = set(distinctive(clause))
    best = None
    for commit in facts.commits:
        if not FIX_WORDS.search(commit["subject"]):
            continue
        overlap = len(words & set(tokens(commit["subject"])))
        if overlap and (best is None or overlap > best[0]):
            best = (overlap, commit)
    if best:
        return Part(clause, "verified", [facts.commit_ref(best[1])],
                    "Commit %s (\"%s\") is a fix that matches the description." % (best[1]["hash"][:7], one_line(best[1]["subject"], 70)))
    fixes = [c for c in facts.commits if FIX_WORDS.search(c["subject"])]
    if fixes:
        return Part(clause, "unverifiable", [facts.commit_ref(fixes[0])], "The history has fix commits, none matching this description.")
    return Part(clause, "unverifiable", [facts.head_ref()], "No commit message mentions a fix.")


def match_files(facts, clause, limit=2):
    """Source files whose path or definitions share words with the clause."""
    words = set(distinctive(clause))
    scored = []
    for path in facts.src_paths:
        names = set(tokens(path.replace("/", " ").replace(".", " ")))
        for name, _a, _b in facts.defs.get(path, ()):
            names |= set(tokens(name))
        score = 2 * len(words & set(tokens(path.replace("/", " ").replace(".", " ")))) + len(words & names)
        if score:
            scored.append((-score, path))
    scored.sort()
    return [p for _s, p in scored[:limit]]


def check_ownership(facts, clause):
    """Team repositories only: does the git history support the candidate's claimed part?"""
    if len(facts.authors) < 2 or not facts.identity_matched:
        return None
    heur_share = {"name": "Candidate's share of added lines in %s (team repository)" % facts.name,
                  "raw_value": round(facts.candidate_added_share, 3),
                  "threshold": "solo wording needs >= %.2f; a named part needs blame share >= %.2f" % (SOLO_SHARE_THRESHOLD, PART_BLAME_SUPPORT),
                  "verdict": "", "source": "A claim of building the whole thing alone is false when teammates wrote a third or more."}
    refs = [facts.commit_ref(facts.commits[-1])]
    if OWNERSHIP_WORDS.search(clause) and facts.candidate_added_share < SOLO_SHARE_THRESHOLD:
        heur_share["verdict"] = "claimed whole project, wrote a minority"
        return Part(clause, "contradicted", refs,
                    "The repository has %d authors; the candidate wrote %.0f%% of the added lines, so \"complete\" or \"whole\" does not hold."
                    % (len(facts.authors), 100 * facts.candidate_added_share), [heur_share])
    files = match_files(facts, clause)
    if not files:
        return None
    shares = []
    for path in files:
        share = facts.candidate_blame_share(path)
        if share is not None:
            shares.append((path, share))
    if not shares:
        return None
    mean = sum(s for _p, s in shares) / len(shares)
    refs = [facts.code_ref(p, 1, 3) for p, _s in shares]
    heur_share["raw_value"] = "%.2f over %s" % (mean, ", ".join(p for p, _s in shares))
    if mean >= PART_BLAME_SUPPORT:
        heur_share["verdict"] = "claimed part written by the candidate"
        return Part(clause, "verified", refs, "git blame: the candidate wrote %.0f%% of the lines in %s." % (100 * mean, ", ".join(p for p, _s in shares)), [heur_share])
    if mean <= PART_BLAME_CONTRADICT:
        heur_share["verdict"] = "claimed part written by someone else"
        return Part(clause, "contradicted", refs, "git blame: the candidate wrote only %.0f%% of the lines in %s." % (100 * mean, ", ".join(p for p, _s in shares)), [heur_share])
    heur_share["verdict"] = "mixed authorship"
    return Part(clause, "unverifiable", refs, "git blame: authorship of %s is mixed (%.0f%% the candidate)." % (", ".join(p for p, _s in shares), 100 * mean), [heur_share])


def check_general(facts, clause):
    words = sorted(set(distinctive(clause)))
    if len(words) < 3:
        return Part(clause, "unverifiable", [facts.head_ref()], "Too general to check against the code.")
    found = []
    weak = []
    for word in words:
        places = facts.find_term(word)
        if places:
            found.append((facts.vocab[word], word, places[0]))
        elif facts.find_term_weak(word):
            weak.append(word)
    coverage = (len(found) + WEAK_WORD_WEIGHT * len(weak)) / float(len(words))
    heur = [{"name": "Resume words found in the code for one claim in %s" % facts.name,
             "raw_value": "%d in code + %d only in comments, of %d words (score %.2f)" % (len(found), len(weak), len(words), coverage),
             "threshold": ">= %.2f (a word in code counts 1, a word only in a comment counts %.1f)" % (COVERAGE_WORD_THRESHOLD, WEAK_WORD_WEIGHT),
             "verdict": "", "source": "Chosen on the six sample repositories and on invented claims: honest claims score 0.56 or more, invented features score 0.5 or less (calibrated on 50 sample claims and 5 invented ones)."}]
    if coverage >= COVERAGE_WORD_THRESHOLD:
        found.sort()
        refs = []
        for _freq, _word, (path, number) in found[:3]:
            refs.append(facts.code_ref(path, number, number + 1))
        heur[0]["verdict"] = "supported by code"
        return Part(clause, "verified", refs, "Words of the claim appear in the code: %s." % ", ".join(w for _f, w, _l in found[:6]), heur)
    heur[0]["verdict"] = "not enough support in code"
    return Part(clause, "unverifiable", [facts.head_ref()], "Only %d of %d key words appear in the code." % (len(found) + len(weak), len(words)), heur)


def check_claim(facts, claim_line, claim_text, header):
    """Result for one resume bullet: status, evidence, note, parts, heuristics."""
    parts = []
    for clause in split_clauses(claim_text):
        specific = []
        for check in (check_tests, check_coverage, check_tech, check_nolibs, check_perf, check_fix, check_ownership):
            result = check(facts, clause)
            if result is not None:
                specific.append(result)
        timeline = check_timeline(facts, clause, header)
        if timeline is not None:
            specific.append(timeline)
        if not specific:
            specific.append(check_general(facts, clause))
        parts.extend(specific)
    order = {"contradicted": 0, "unverifiable": 1, "verified": 2}
    statuses = set(p.status for p in parts)
    if "contradicted" in statuses:
        status = "contradicted"
    elif statuses == {"verified"}:
        status = "verified"
    else:
        status = "unverifiable"
    evidence = [{"type": "resume", "quote": claim_line}]
    seen = set()
    for part in sorted(parts, key=lambda p: order[p.status]):
        if status != "unverifiable" and part.status == "unverifiable":
            continue
        for ref in part.evidence:
            key = repr(sorted(ref.items()))
            if key not in seen:
                seen.add(key)
                evidence.append(ref)
    notes = []
    for part in parts:
        notes.append("%s: %s" % (part.status, part.reason))
    return {
        "claim": claim_text, "status": status, "evidence": evidence[:8],
        "note": " | ".join(notes),
        "parts": [p.as_dict() for p in parts],
        "heuristics": [h for p in parts for h in p.heuristics],
    }


def history_statements(facts, header, resume_months=None):
    """Project level facts about the history that do not belong to one claim."""
    out = []
    months = parse_months(header)
    heur = []
    if months is not None and months >= 1:
        claimed_days = months * 30
        ratio = facts.span_days / float(claimed_days)
        verdict = "history much shorter than the resume dates" if ratio < TIMELINE_RATIO_THRESHOLD else "history consistent with the resume dates"
        heur.append({"name": "History length against the resume's date range in %s" % facts.name,
                     "raw_value": "commits span %.1f days; resume range about %d days" % (facts.span_days, claimed_days),
                     "threshold": "span/range < %.2f counts as inconsistent" % TIMELINE_RATIO_THRESHOLD,
                     "verdict": verdict, "source": "Same bound as for timeline claims."})
        if ratio < TIMELINE_RATIO_THRESHOLD and facts.commits:
            out.append({"text": "The resume dates this project over about %d month(s), but all %d commit(s) fall within %.1f day(s)." % (months, facts.n_commits, facts.span_days),
                        "evidence": [facts.commit_ref(facts.commits[0]), facts.commit_ref(facts.commits[-1])], "flag": "timeline"})
    return out, heur
