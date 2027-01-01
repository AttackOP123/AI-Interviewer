"""Job requirements: what each one asks for, and what a repository shows about it.

A requirement is mapped to a category by keywords in its text. A detector then
looks for real code that shows the category. Detection says "the repository
contains this", never "the candidate understands this": levels come only from
the interview.
"""

import re

from .common import STOPWORDS, tokens


def _scan(facts, pattern, paths=None, limit=3, flags=re.I):
    """Code-only lines matching a regex: [(path, line)]."""
    regex = re.compile(pattern, flags)
    found = []
    for path in (paths if paths is not None else facts.src_paths):
        for number, text in enumerate(facts.clean.get(path, ()), 1):
            if regex.search(text) and (path, number) not in facts.injection_lines:
                found.append((path, number))
                if len(found) >= limit:
                    return found
    return found


def _refs(facts, places):
    return [facts.code_ref(path, number, number + 2) for path, number in places]


def d_programming(f):
    if len(f.src_paths) >= 2 and f.loc >= 150:
        first = [(p, 1) for p in f.src_paths[:2]]
        return _refs(f, first), "%d source files, %d lines of code" % (len(f.src_paths), f.loc)


def d_testing(f):
    if f.static_tests["count"] > 0:
        path, number = f.static_tests["first"]
        refs = [f.code_ref(path, number, number + 2)]
        if f.run_tests:
            refs.append(f.build_ref(f.run_tests["quote"]))
        return refs, "%d test functions in %d test file(s)" % (f.static_tests["count"], len(f.test_paths))


def d_design(f):
    note = f.design_note()
    if note:
        return [f.code_ref(*note)], "a design decision is explained in the code"


def d_version_control(f):
    if f.n_commits >= 5:
        words = sum(1 for c in f.commits if len(c["subject"].split()) >= 3)
        if words >= f.n_commits * 0.6:
            return [f.commit_ref(f.commits[0]), f.commit_ref(f.commits[-1])], \
                "%d commits with descriptive messages" % f.n_commits


def d_database(f):
    hits = _scan(f, r"\b(select\s.+\sfrom|insert\s+into|create\s+table|sqlite3|psycopg|jdbc:|mysql|postgres|mongodb|sqlalchemy)\b")
    if hits:
        return _refs(f, hits), "database or SQL code"
    hits = _scan(f, r"(json\.(dump|load)|open\(.*['\"][wa]b?['\"]|writeFile|readFile|ObjectOutputStream|fstream|fopen|ofstream)")
    if hits:
        return _refs(f, hits), "data stored in files"


def d_sql(f):
    hits = _scan(f, r"\b(select\s.+\sfrom|insert\s+into|create\s+table|create\s+index|join\s+\w+\s+on|group\s+by)\b")
    if hits:
        return _refs(f, hits), "SQL statements in the code"


def d_http(f):
    hits = _scan(f, r"(http\.server|BaseHTTPRequestHandler|express\(|createServer|flask|fastapi|HttpServer|@app\.route|"
                    r"\burllib\.request|\brequests\.(get|post)|fetch\(|HttpClient|do_GET|app\.(get|post)\()")
    if hits:
        return _refs(f, hits), "HTTP server or client code"


def d_etl(f):
    hits = _scan(f, r"(csv\.|read_csv|json\.load|\bparse\w*\(|\btransform\w*\(|\bextract\w*\(|\bload\w*\()")
    if hits:
        return _refs(f, hits), "code that reads, transforms and writes data"


def d_quality(f):
    hits = _scan(f, r"(validat|raise\s+\w*Error|isinstance\(|malformed|duplicate|missing|sanitiz|throw new \w*Exception)")
    if hits:
        return _refs(f, hits), "input checks and error handling"


def d_automation(f):
    hits = _scan(f, r"(cron|schedule|setInterval|setTimeout|sched\.|\.github/workflows|crontab)")
    paths = [p for p in f.paths if p.startswith(".github/workflows") or p.lower().endswith(("makefile", "build.sh"))]
    if hits:
        return _refs(f, hits), "scheduling code"
    if paths:
        return [f.code_ref(paths[0], 1, 3)] if paths[0] in f.lines else [f.head_ref()], "build or workflow automation files"


def d_cli(f):
    hits = _scan(f, r"(argparse|sys\.argv|process\.argv|getopt|int main\s*\(|String\[\]\s+args|\bcmd\b)")
    if hits:
        return _refs(f, hits), "command line interface"


def d_frontend(f):
    paths = [p for p in f.paths if p.lower().endswith((".html", ".css"))]
    if paths:
        return [f.head_ref()], "HTML or CSS files"


def d_algorithms(f):
    hits = _scan(f, r"\b(heap|priority|queue|graph|tree|sort|hash|cache|lru|dijkstra|binary search|linked list|bfs|dfs)\w*")
    if len(hits) >= 2:
        return _refs(f, hits), "data structure or algorithm code"


def d_docs(f):
    paths = [p for p in f.doc_paths if p.lower().startswith("readme")]
    if paths:
        return [f.code_ref(paths[0], 1, 3)], "a README"


CATEGORIES = (
    ("sql", r"\bsql\b|relational|joins?\b|subquer", d_sql),
    ("database", r"database|data ?base|storing data|storage|postgres|sqlite|mysql|data store|tables?\b|schema|persist", d_database),
    ("http", r"\bapi\b|\bhttp\b|\brest\b|endpoint|web service|\bweb\b", d_http),
    ("etl", r"\betl\b|pipeline|extract|transform|data processing|csv|json", d_etl),
    ("quality", r"data quality|validation|missing values|duplicates|wrong types|checks?\b", d_quality),
    ("automation", r"schedul|cron|automat|workflow|\bjobs?\b|ci/cd", d_automation),
    ("testing", r"\btests?\b|testing|\bqa\b|unit test", d_testing),
    ("design", r"design|architect|trade-?off|reasoning|constraint", d_design),
    ("version_control", r"\bgit\b|version control|commit|history", d_version_control),
    ("frontend", r"front-?end|\bui\b|\bdom\b|browser|html|css|responsive", d_frontend),
    ("cli", r"command line|\bcli\b|\btool\b|terminal|shell", d_cli),
    ("algorithms", r"algorithm|data structure|complexity|\bsystems?\b", d_algorithms),
    ("programming", r"programming|program|software|code|language|service|develop", d_programming),
)


def category_of(requirement):
    low = requirement.lower()
    for name, pattern, detector in CATEGORIES:
        if re.search(pattern, low):
            return name, detector
    return None, None


GENERIC_REQ_WORDS = frozenset("""write written can you your explain what about with that and the for any other own project
experience having have using language complete program service organised more than one file files must nice
good bonus know understand able ability knowledge basic strong plus""".split())


def requirement_weights(job_lines):
    """Map each bulleted requirement line (stripped) to 2 (must have) or 1 (nice to have)."""
    weight = 2
    result = {}
    for line in job_lines:
        low = line.strip().lower().strip("*_: ")
        if re.search(r"nice[- ]to[- ]have|good to have|preferred|bonus|plus point|desirable", low) and not line.strip().startswith(("-", "*")):
            weight = 1
        elif re.search(r"must[- ]have|required|essential|mandatory", low) and not line.strip().startswith(("-", "*")):
            weight = 2
        elif line.strip().startswith("#"):
            weight = 2
        elif line.strip().startswith(("-", "*", "\u2022")):
            result[line.strip()] = weight
    return result


def detect(facts, requirement):
    """(category, refs, note) for a requirement and one repository, or (category, None, None)."""
    name, detector = category_of(requirement)
    if detector is not None:
        found = detector(facts)
        if found:
            return name, found[0], found[1]
        return name, None, None
    # fallback (only for requirements that no category describes): distinctive words of the requirement that the code uses
    words = [w for w in tokens(requirement) if w not in GENERIC_REQ_WORDS and len(w) >= 5]
    hits = []
    for word in sorted(set(words)):
        places = facts.find_term(word)
        if places:
            hits.append(places[0])
    if len(hits) >= 2:
        return name or "words", _refs(facts, hits[:3]), "code that uses the words of the requirement"
    return name, None, None
