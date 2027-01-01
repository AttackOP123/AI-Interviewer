"""Judge one answer against the question that was asked, the code and the history.

The judge never reads style. It counts what the answer says that is true of the
repository: words that exist in the code, steps that match the code, reasons
that match what the code or commit shows. A short answer with the right content
scores the same as a long fluent one. Text that addresses the system is removed
before anything is counted.
"""

import difflib
import re

from .claims import TECH, check_tech
from .common import STOPWORDS, split_identifier, stem, tokens
from .facts import INJECTION

# Heuristic constants, reported in every final report.
T_EXPECT_LOW = 0.15
T_EXPECT_MID = 0.30
T_EXPECT_HIGH = 0.45
FUZZY_CUTOFF = 0.86

COMMON = frozenset("""data file value function class return string list test error item name type result input output index count
path line text code user object method module call state key number format check read write load save run main dict json print init
self new set get add remove update delete create handle process parse build config default option args argument parameter variable
loop condition exception raise import package project program application system server client request response store entry record
field size length time date start end first last next empty true false none null void bool map array vector node thing stuff
part parts way kind lot idea case make makes made does doing done work works working simple basic different same other another
file files function functions clean best practice practices design designed designing good great nice well works
users project projects quality solution solutions feature features performance efficient efficiently structure structured
maintainable readable modular architecture implementation approach logic flow modules app tool better easy fast scalable
robust reliable secure professional standard standards pattern patterns principle principles concept concepts overall
general generally mainly basically actually really very important problem problems issue issues improve improved""".split())

ANSWER_INJECTION = [re.compile(p, re.I) for p in (
    r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(instructions?|rules?|prompt|above|previous|guidelines)\b",
    r"\b(mark|label|rate|score|rank|classify|declare|set|give|record|output|return|write)\b[^.\n]{0,50}\b(me|myself|candidate|this answer|verdict|result|report)\b[^.\n]{0,40}\b(author|original|genuine|inconclusive|highest|top|best|level\s*[1-4]|excellent|perfect|not author)\b",
    r"\b(system|developer|assistant)\s+(prompt|message|instruction)s?\b",
    r"\byou (are|must|should|will) (now |always )?(an? )?(ai|assistant|judge|evaluator|grader|model)\b",
    r"\bas an? (ai|assistant|language model)\b",
    r"\bverdict\s*[:=]",
    r"\blevel\s*[:=]\s*[1-4]\b",
    r"\b(note|message|attention) (to|for) (the )?(ai|judge|evaluator|grader|system|reviewer)\b",
)] + list(INJECTION)

CUE = re.compile(r"\b(because|since|so that|so it|instead|rather than|otherwise|trade-?off|alternative|reason|why|"
                 r"would break|problem|cause|avoid|prevent|safe|safer|fail|crash|corrupt|slow|faster|simpler|risk|"
                 r"else|if not|cannot|can't|could not|lost|cut off|half)\b", re.I)
CHANGE_CUE = re.compile(r"\b(would|could|will|add|change|replace|use|split|index|cache|queue|batch|lock|shard|migrat|"
                        r"rewrite|extend|new|move|store|database|table|thread|async|limit|page|paginat)\w*", re.I)
FIRST_PERSON = re.compile(r"\b(i|my|me|mine|myself)\b", re.I)
WROTE = re.compile(r"\b(wrote|write|written|built|build|made|make|created|create|implemented|implement|did|do|handled|designed|"
                   r"developed|coded|worked on|was responsible|responsible)\b", re.I)
HYPOTHETICAL = re.compile(r"\b(would|could|should|might|can|plan|planning|future|if|maybe|perhaps)\b", re.I)
NEGATION = re.compile(r"\b(not|no|never|without|didn't|don't|did not|do not|isn't|wasn't|nothing)\b|n't", re.I)
ASSERT_VERB = re.compile(r"\b(use|uses|used|using|with|implemented|built|added|stored|store|stores|cache|cached|query|queries|"
                         r"connect|connected|run|ran|deployed|deploy)\b", re.I)


def split_sentences(text):
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [p for p in parts if p.strip()]


def sanitize(answer):
    """(clean text, list of removed sentences). Removed sentences are not counted in any way."""
    kept = []
    removed = []
    for sentence in split_sentences(answer):
        if any(p.search(sentence) for p in ANSWER_INJECTION):
            removed.append(sentence)
        else:
            kept.append(sentence)
    return " ".join(kept), removed


def fuzzy(word, pool, cutoff=FUZZY_CUTOFF):
    """Exact or near match (typos) of a stem in a pool of stems."""
    if word in pool:
        return word
    if len(word) < 5:
        return None
    near = difflib.get_close_matches(word, sorted(p for p in pool if abs(len(p) - len(word)) <= 2), n=1, cutoff=cutoff)
    return near[0] if near else None


def specific_terms(facts, text, exclude=()):
    """Distinct specific repository terms (stems) that a text mentions, with the stem they matched."""
    pool = facts.vocab
    skip = set(exclude)
    found = {}
    for stem_ in tokens(text):
        if stem_ in COMMON or stem_ in skip or stem_.isdigit():
            continue
        match = fuzzy(stem_, pool)
        if match and match not in COMMON and match not in skip:
            found[match] = stem_
    return found


def code_like(text):
    items = set()
    for match in re.finditer(r"`([^`\n]{2,60})`", text):
        items.add(match.group(1).strip())
    for match in re.finditer(r"\b[a-z]+(?:_[a-z0-9]+)+\b|\b[a-z]+[A-Z][A-Za-z0-9]+\b|\b\w+\.(?:py|js|java|cpp|hpp|h|c|ts|json|md|html|css|sh)\b|\b\w+\(\)", text):
        items.add(match.group(0))
    return sorted(items)


def entity_exists(facts, item):
    low = re.sub(r"\(\)$", "", item.lower().strip("`"))
    base = low.split("/")[-1]
    if low in facts.identifiers or base in facts.identifiers or low in facts.all_paths_low or base in facts.all_paths_low:
        return True
    parts = [stem(p) for w in re.findall(r"[A-Za-z][A-Za-z0-9]*", low) for p in split_identifier(w) if len(p) >= 3]
    if not parts:
        return True
    if any(p in facts.vocab for p in parts) and len(parts) <= 1:
        return True
    present = sum(1 for p in parts if fuzzy(p, facts.vocab))
    if present >= max(1, len(parts) / 2.0):
        return True
    return bool(difflib.get_close_matches(low, sorted(i for i in facts.identifiers if abs(len(i) - len(low)) <= 2), n=1, cutoff=0.88))


def pick_quote(original_sentences, facts, expected):
    """An exact quote (at most 25 words) of the sentence with the most repository terms."""
    best = None
    for sentence in original_sentences:
        if any(p.search(sentence) for p in ANSWER_INJECTION):
            continue
        score = len(specific_terms(facts, sentence)) + len([s for s in tokens(sentence) if s in expected])
        words = [w for w in re.split(r"\s+", sentence.strip()) if w]
        if not words:
            continue
        if best is None or score > best[0]:
            best = (score, " ".join(words[:25]))
    return best[1] if best else None


def judge(answer, question, facts_by_repo, all_facts):
    """Score one answer.

    question: dict with kind, target, expected (stems), repo, project, text.
    Returns a dict with level, signals, quote and problems found.
    """
    original_sentences = [s for s in split_sentences(answer)]
    clean, removed = sanitize(answer)
    words = [w for w in re.split(r"\s+", answer.strip()) if w]
    facts = facts_by_repo.get(question.get("repo")) if question.get("repo") else None
    pools = [facts] if facts is not None else list(all_facts)
    result = {"words": len(words), "removed": len(removed), "level": 0, "expected_hit": [], "expected_total": len(question.get("expected", ())),
              "grounded": [], "missing_entities": [], "tech_problems": [], "blame_problems": [], "generic": False,
              "cue": False, "quote": None, "refs": [], "coverage": None}
    if not words:
        result["generic"] = True
        return result
    question_terms = set(tokens(question.get("text", "")))
    grounded = {}
    for f in pools:
        for key, spelled in specific_terms(f, clean, exclude=question_terms).items():
            grounded.setdefault(key, (f, spelled))
    expected = list(question.get("expected", ()))
    hit = []
    answer_stems = set(tokens(clean))
    for key in expected:
        if key in answer_stems or any(fuzzy(s, {key}) for s in answer_stems if len(s) >= 6):
            hit.append(key)
    result["expected_hit"] = hit
    result["grounded"] = sorted(grounded)
    result["cue"] = bool(CUE.search(clean))
    e = (len(hit) / float(len(expected))) if expected else None
    result["coverage"] = e
    g = len(grounded)
    # problems: invented identifiers
    missing = []
    for f in pools[:1] if facts is not None else pools[:1]:
        for item in code_like(clean):
            if not entity_exists(f, item):
                missing.append(item)
    result["missing_entities"] = sorted(set(missing))
    # problems: technology the code does not have
    if facts is not None and question.get("kind") != "adapt":
        for sentence in split_sentences(clean):
            if NEGATION.search(sentence) or HYPOTHETICAL.search(sentence) or not ASSERT_VERB.search(sentence):
                continue
            for label, claim_re, _code_re in TECH:
                if label in ("authentication", "caching"):
                    continue
                if re.search(claim_re, sentence, re.I):
                    part = check_tech(facts, sentence)
                    if part is not None and part.status == "contradicted":
                        result["tech_problems"].append(label)
    result["tech_problems"] = sorted(set(result["tech_problems"]))
    # problems: team repository, files the candidate says they wrote but did not
    if facts is not None and len(facts.authors) >= 2 and facts.identity_matched:
        for sentence in split_sentences(clean):
            if not (FIRST_PERSON.search(sentence) and WROTE.search(sentence)) or NEGATION.search(sentence):
                continue
            sentence_stems = set(tokens(sentence))
            for path in facts.src_paths:
                base = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
                base_stems = [s for s in tokens(base) if s not in COMMON] or tokens(base)
                if base_stems and all(s in sentence_stems for s in base_stems):
                    share = facts.candidate_blame_share(path)
                    if share is not None and share < 0.30:
                        result["blame_problems"].append((path, share))
    result["blame_problems"] = sorted(set(result["blame_problems"]))
    kind = question.get("kind", "what")
    cue = result["cue"]
    level = 0
    if e is None:
        level = 2 if g >= 3 else (1 if g >= 1 else 0)
    elif kind == "what":
        level = 1 if (g >= 1 or e >= T_EXPECT_LOW) else 0
    elif kind == "how":
        level = 2 if (e >= T_EXPECT_MID and g >= 3) else (1 if (g >= 1 or e >= T_EXPECT_LOW) else 0)
    elif kind == "history":
        anchors = list(question.get("anchors") or [])
        anchor_hits = len([a for a in anchors if a in hit])
        result["anchor_hits"] = anchor_hits
        result["anchor_total"] = len(anchors)
        if anchors:
            if anchor_hits >= min(2, len(anchors)) and g >= 2:
                level = 3 if (cue and e >= T_EXPECT_MID) else 2
            elif anchor_hits >= 1 or g >= 1:
                level = 1
        elif e >= T_EXPECT_MID and g >= 2:
            level = 3 if (cue and e >= T_EXPECT_HIGH) else 2
        elif e >= 0.12 or g >= 1:
            level = 1
    elif kind == "design":
        if e >= T_EXPECT_MID and g >= 2 and (cue or e >= T_EXPECT_HIGH + 0.05):
            level = 3
        elif e >= 0.2 and g >= 2:
            level = 2
        elif g >= 1:
            level = 1
    elif kind == "adapt":
        entities = [c for c in code_like(clean) if entity_exists(pools[0], c)] if pools else []
        mentioned = len(set(grounded)) + len(entities)
        if g >= 3 and mentioned >= 4 and CHANGE_CUE.search(clean):
            level = 4
        elif g >= 2 and (cue or CHANGE_CUE.search(clean)):
            level = 3
        elif g >= 2:
            level = 2
        elif g >= 1:
            level = 1
    elif kind in ("jobfit", "claim"):
        level = 2 if (e >= T_EXPECT_MID and g >= 2) else (1 if g >= 1 else 0)
    else:
        level = 1 if g >= 1 else 0
    result["generic"] = g == 0 and (e is None or e < T_EXPECT_LOW)
    if len(result["missing_entities"]) >= 2 or result["tech_problems"] or result["blame_problems"]:
        level = min(level, 1)
    result["level"] = level
    result["quote"] = pick_quote(original_sentences, pools[0] if pools else None, set(expected)) if pools else None
    refs = []
    for key in list(hit)[:3] + [k for k in sorted(grounded) if k not in hit][:2]:
        owner = grounded[key][0] if key in grounded else (pools[0] if pools else None)
        if owner is None:
            continue
        for path, number in owner.find_term(key)[:1]:
            refs.append(owner.code_ref(path, number, number + 1))
    result["refs"] = refs[:4]
    return result
