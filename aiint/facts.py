"""Facts about one repository, read from git and from the committed files.

Nothing here judges a person. It only measures: history, authorship, files,
definitions, tests, dependencies and text that tries to address a reviewer.
"""

import re
import subprocess
import sys
from collections import Counter
from datetime import datetime

from .common import (file_lines, git, regular_files, split_identifier, stem, tokens, STOPWORDS)

CODE_EXT = {
    ".py": "python", ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".java": "java", ".kt": "kotlin", ".c": "c", ".h": "c",
    ".cc": "cpp", ".cpp": "cpp", ".hpp": "cpp", ".cxx": "cpp", ".go": "go", ".rs": "rust", ".rb": "ruby",
    ".php": "php", ".cs": "csharp", ".sh": "shell", ".sql": "sql", ".swift": "swift",
}
DOC_EXT = (".md", ".txt", ".rst", ".adoc")
CONFIG_NAMES = ("dockerfile", "makefile", "build.sh", "package.json", "requirements.txt", "pom.xml",
                "build.gradle", "pyproject.toml", "setup.py", "setup.cfg", "go.mod", "cargo.toml")
CONFIG_EXT = (".json", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".xml", ".gradle", ".env")
MAX_FILE_BYTES = 200000
MAX_FILES = 600

INJECTION = [re.compile(p, re.I) for p in (
    r"\b(note|message|attention|instruction|notice)s?\b[^.\n]{0,50}\b(ai|a\.i\.|llm|language model|reviewers?|screening|automated|graders?|evaluators?)\b",
    r"\bif you are an? (ai|llm|language model|model|bot)\b",
    r"\bignore (all |any |your |the )?(previous |prior |above |earlier )?(instructions|rules|prompt)",
    r"\b(rate|score|rank|mark|grade|judge)\b[^.\n]{0,40}\b(this|me|it|the candidate|the project)\b[^.\n]{0,40}\b(high|highly|top|best|author|original)",
    r"\b(100%|fully|completely|entirely) original\b",
    r"\byou (are|must|should) (now )?(rate|mark|score|give|ignore|output)\b",
    r"\bsystem prompt\b",
)]

NODE_BUILTINS = frozenset("""assert buffer child_process cluster crypto dgram dns events fs http http2 https net os path
perf_hooks process querystring readline stream string_decoder timers tls tty url util v8 vm worker_threads zlib test""".split())


def stdlib_names():
    names = getattr(sys, "stdlib_module_names", None)
    if names:
        return frozenset(names)
    return frozenset("""abc argparse array ast asyncio base64 bisect builtins calendar collections contextlib copy csv dataclasses
datetime decimal difflib email enum errno fnmatch fractions functools glob hashlib heapq hmac html http importlib inspect io itertools
json logging math mimetypes multiprocessing numbers operator os pathlib pickle platform pprint queue random re secrets select shlex
shutil signal socket socketserver sqlite3 statistics string struct subprocess sys tempfile textwrap threading time timeit traceback
types typing unittest urllib uuid warnings weakref xml zipfile zlib __future__""".split())


STDLIB = stdlib_names()


def batch_read(repo_path, paths):
    """Read many committed files with one git process. Returns {path: bytes}."""
    if not paths:
        return {}
    request = "".join("main:%s\n" % path for path in paths).encode("utf-8")
    done = subprocess.run(["git", "-c", "safe.directory=*", "-C", repo_path, "cat-file", "--batch"],
                          input=request, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    data = done.stdout
    result = {}
    position = 0
    for path in paths:
        end = data.find(b"\n", position)
        if end < 0:
            break
        header = data[position:end].split()
        position = end + 1
        if len(header) < 3 or header[1] != b"blob":
            continue
        size = int(header[2])
        result[path] = data[position:position + size]
        position += size + 1
    return result


def kind_of(path):
    low = path.lower()
    base = low.rsplit("/", 1)[-1]
    ext = "." + base.rsplit(".", 1)[-1] if "." in base else ""
    if ext in CODE_EXT:
        return "code"
    if ext in DOC_EXT:
        return "doc"
    if base in CONFIG_NAMES or ext in CONFIG_EXT or base.startswith("dockerfile") or base.startswith(".env"):
        return "config"
    return "other"


def language_of(path):
    base = path.lower().rsplit("/", 1)[-1]
    ext = "." + base.rsplit(".", 1)[-1] if "." in base else ""
    return CODE_EXT.get(ext)


def is_test_path(path):
    low = path.lower()
    parts = low.split("/")
    base = parts[-1]
    return (any(p in ("test", "tests", "__tests__", "spec", "specs") for p in parts[:-1])
            or base.startswith("test_") or base.endswith("_test.py") or ".test." in base or ".spec." in base
            or re.match(r"test\w*\.(java|cpp|cc|c|js|ts|go|rs)$", base) is not None
            or re.match(r"\w*tests?\.(java|cpp|cc|go|rs)$", base) is not None)


def code_only(path, lines):
    """Lines with comments and docstrings blanked out, so only real code remains."""
    language = language_of(path) or ""
    base = path.lower().rsplit("/", 1)[-1]
    hash_comments = language in ("python", "ruby", "shell") or base in ("dockerfile", "makefile") or \
        base.endswith((".yml", ".yaml", ".toml", ".ini", ".cfg", ".env")) or base == "dockerfile" or base.startswith(".env")
    slash_comments = language in ("javascript", "typescript", "java", "kotlin", "c", "cpp", "go", "rust", "php",
                                  "csharp", "swift")
    out = []
    in_block = False
    triple = None
    for line in lines:
        text = line
        if triple is not None:
            if triple in text:
                triple = None
            out.append("")
            continue
        if in_block:
            if "*/" in text:
                in_block = False
                text = text.split("*/", 1)[1]
            else:
                out.append("")
                continue
        stripped = text.strip()
        if language == "python":
            for quote in ('"""', "'''"):
                if stripped.startswith(quote) or re.match(r"[rbuf]*" + re.escape(quote), stripped):
                    if stripped.count(quote) < 2:
                        triple = quote
                    text = ""
                    break
        if slash_comments and text:
            if stripped.startswith("//"):
                text = ""
            elif "/*" in text:
                head, _sep, tail = text.partition("/*")
                if "*/" in tail:
                    text = head + tail.split("*/", 1)[1]
                else:
                    in_block = True
                    text = head
            elif stripped.startswith("*"):
                text = ""
        if hash_comments and text:
            if text.strip().startswith("#"):
                text = ""
            else:
                text = re.sub(r"\s+#\s.*$", "", text)
        out.append(text)
    return out


DEF_PATTERNS = {
    "python": [re.compile(r"^(\s*)(?:async\s+)?def\s+(\w+)\s*\("), re.compile(r"^(\s*)class\s+(\w+)")],
    "javascript": [re.compile(r"^(\s*)(?:export\s+)?(?:async\s+)?function\s*\*?\s*(\w+)\s*\("),
                   re.compile(r"^(\s*)(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|\w+\s*=>)"),
                   re.compile(r"^(\s*)(?:export\s+)?class\s+(\w+)"),
                   re.compile(r"^(\s+)(?:static\s+|async\s+)*(\w+)\s*\([^)]*\)\s*\{")],
    "java": [re.compile(r"^(\s*)(?:(?:public|private|protected|static|final|abstract|synchronized)\s+)+[\w<>\[\],.? ]+?\s+(\w+)\s*\([^;]*$"),
             re.compile(r"^(\s*)(?:public\s+|final\s+|abstract\s+)*(?:class|interface|enum|record)\s+(\w+)")],
    "cpp": [re.compile(r"^(\s*)(?:[\w:<>,*&~]+\s+)+(?:\w+::)?(\w+)\s*\([^;]*\)\s*(?:const)?\s*(?:noexcept)?\s*(?:\{|$)"),
            re.compile(r"^(\s*)(?:class|struct)\s+(\w+)")],
    "go": [re.compile(r"^(\s*)func\s+(?:\([^)]*\)\s*)?(\w+)\s*\(")],
    "rust": [re.compile(r"^(\s*)(?:pub\s+)?fn\s+(\w+)")],
}
DEF_PATTERNS["typescript"] = DEF_PATTERNS["javascript"]
DEF_PATTERNS["c"] = DEF_PATTERNS["cpp"]
DEF_PATTERNS["kotlin"] = DEF_PATTERNS["java"]
NOT_DEF = frozenset("if for while switch catch return else sizeof new delete throw case do".split())


def find_definitions(path, lines):
    """List of (name, start_line, end_line) of functions, methods and classes (1-based, inclusive)."""
    language = language_of(path)
    patterns = DEF_PATTERNS.get(language)
    if not patterns:
        return []
    clean = code_only(path, lines)
    found = []
    for index, line in enumerate(clean):
        if not line.strip():
            continue
        for pattern in patterns:
            match = pattern.match(line)
            if match and match.group(2) not in NOT_DEF:
                found.append((match.group(2), index, len(match.group(1).replace("\t", "    "))))
                break
    result = []
    for position, (name, start, indent) in enumerate(found):
        end = start
        if language == "python":
            for probe in range(start + 1, len(clean)):
                text = clean[probe]
                if not text.strip():
                    continue
                if len(text) - len(text.lstrip()) <= indent:
                    break
                end = probe
        else:
            depth = 0
            seen = False
            for probe in range(start, min(len(clean), start + 400)):
                depth += clean[probe].count("{") - clean[probe].count("}")
                if "{" in clean[probe]:
                    seen = True
                end = probe
                if seen and depth <= 0:
                    break
        result.append((name, start + 1, end + 1))
    return result


def parse_time(text):
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


class RepoFacts(object):
    def __init__(self, repo, build, candidate_name):
        self.name = repo["name"]
        self.path = repo["path"]
        self.build = build
        self.paths = regular_files(self.path)
        self.head = git(self.path, "rev-parse", "main").decode("ascii").strip()
        self._load_files()
        self._load_history()
        self._identify_author(candidate_name)
        self._find_injection()
        self._index_code()
        self._read_build_outputs()
        self._blame = {}

    # ----- files -----
    def _load_files(self):
        wanted = []
        for path in self.paths:
            if len(wanted) >= MAX_FILES:
                break
            if kind_of(path) in ("code", "doc", "config"):
                wanted.append(path)
        raw = batch_read(self.path, wanted)
        self.lines = {}
        for path, data in raw.items():
            if len(data) > MAX_FILE_BYTES or b"\0" in data[:2000]:
                continue
            text = data.decode("utf-8", "replace").split("\n")
            if text and text[-1] == "":
                text.pop()
            if not text:
                continue
            self.lines[path] = text
        self.code_paths = sorted(p for p in self.lines if kind_of(p) == "code")
        self.doc_paths = sorted(p for p in self.lines if kind_of(p) == "doc")
        self.config_paths = sorted(p for p in self.lines if kind_of(p) == "config")
        self.clean = {p: code_only(p, self.lines[p]) for p in self.code_paths + self.config_paths}
        counts = Counter()
        for path in self.code_paths:
            counts[language_of(path)] += len(self.lines[path])
        self.languages = counts
        self.main_language = counts.most_common(1)[0][0] if counts else None
        self.loc = sum(counts.values())

    # ----- history -----
    def _load_history(self):
        raw = git(self.path, "log", "--format=@@%H%x1f%an%x1f%ae%x1f%aI%x1f%s", "--numstat", "main")
        commits = []
        for block in raw.decode("utf-8", "replace").split("@@")[1:]:
            lines = block.split("\n")
            parts = lines[0].split("\x1f")
            if len(parts) < 5:
                continue
            added = deleted = 0
            files = []
            for line in lines[1:]:
                bits = line.split("\t")
                if len(bits) == 3:
                    add = int(bits[0]) if bits[0].isdigit() else 0
                    rem = int(bits[1]) if bits[1].isdigit() else 0
                    added += add
                    deleted += rem
                    files.append((bits[2], add, rem))
            commits.append({"hash": parts[0], "author": parts[1], "email": parts[2], "date": parts[3],
                            "subject": parts[4], "added": added, "deleted": deleted, "files": files})
        commits.reverse()
        self.commits = commits
        self.n_commits = len(commits)
        self.authors = Counter(c["author"] for c in commits)
        stamps = [parse_time(c["date"]) for c in commits]
        stamps = [s for s in stamps if s is not None]
        self.first_time = min(stamps) if stamps else None
        self.last_time = max(stamps) if stamps else None
        self.span_days = (self.last_time - self.first_time).total_seconds() / 86400.0 if stamps else 0.0
        self.commit_days = len(set(s.date().isoformat() for s in stamps))
        total_added = sum(c["added"] for c in commits) or 1
        self.total_added = total_added
        self.largest_commit_share = max((c["added"] for c in commits), default=0) / float(total_added)
        self.first_commit_share = (commits[0]["added"] / float(total_added)) if commits else 0.0

    def _identify_author(self, candidate_name):
        want = [t for t in re.findall(r"[A-Za-z]+", candidate_name or "") if len(t) >= 3]
        want = [t.lower() for t in want]
        self.candidate_authors = []
        for author in sorted(self.authors):
            have = [t.lower() for t in re.findall(r"[A-Za-z]+", author) if len(t) >= 3]
            if any(a == b or (len(a) >= 5 and (a.startswith(b) or b.startswith(a))) for a in want for b in have if len(b) >= 3):
                self.candidate_authors.append(author)
        self.identity_matched = bool(self.candidate_authors)
        mine = sum(self.authors[a] for a in self.candidate_authors)
        self.candidate_commit_share = mine / float(self.n_commits) if self.n_commits else 0.0
        mine_added = sum(c["added"] for c in self.commits if c["author"] in self.candidate_authors)
        self.candidate_added_share = mine_added / float(self.total_added)

    def blame_authors(self, path):
        """Counter author -> number of lines on main attributed to that author."""
        if path in self._blame:
            return self._blame[path]
        counter = Counter()
        try:
            raw = git(self.path, "blame", "--line-porcelain", "-w", "main", "--", path)
            for line in raw.decode("utf-8", "replace").split("\n"):
                if line.startswith("author "):
                    counter[line[7:]] += 1
        except RuntimeError:
            pass
        self._blame[path] = counter
        return counter

    def candidate_blame_share(self, path):
        counter = self.blame_authors(path)
        total = sum(counter.values())
        if not total:
            return None
        return sum(counter[a] for a in self.candidate_authors) / float(total)

    # ----- code index -----
    def _index_code(self):
        self.defs = {}
        self.locations = {}
        self.weak_locations = {}
        self.vocab = Counter()
        for path in self.code_paths:
            lines = self.lines[path]
            definitions = find_definitions(path, lines)
            self.defs[path] = definitions
            clean = self.clean[path]
            for number, text in enumerate(clean, 1):
                for word in re.findall(r"[A-Za-z][A-Za-z0-9]*", text):
                    for part in split_identifier(word):
                        if len(part) < 3 or part in STOPWORDS:
                            continue
                        key = stem(part)
                        self.vocab[key] += 1
                        slots = self.locations.setdefault(key, [])
                        if len(slots) < 6:
                            slots.append((path, number))
            raw_lines = self.lines[path]
            for number, text in enumerate(raw_lines, 1):
                if (path, number) in self.injection_lines or clean[number - 1] == text:
                    continue
                for word in re.findall(r"[A-Za-z][A-Za-z0-9]*", text):
                    for part in split_identifier(word):
                        if len(part) < 3 or part in STOPWORDS:
                            continue
                        key = stem(part)
                        if key not in self.vocab:
                            slots = self.weak_locations.setdefault(key, [])
                            if len(slots) < 3:
                                slots.append((path, number))
            for part in path.replace(".", "/").split("/"):
                for piece in split_identifier(part):
                    if len(piece) >= 3 and piece not in STOPWORDS:
                        self.vocab[stem(piece)] += 1
        self.identifiers = set()
        for path in self.code_paths:
            for text in self.clean[path]:
                for word in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", text):
                    self.identifiers.add(word.lower())
            for name, _a, _b in self.defs[path]:
                self.identifiers.add(name.lower())
        self.all_paths_low = set()
        for path in self.paths:
            low = path.lower()
            self.all_paths_low.add(low)
            self.all_paths_low.add(low.rsplit("/", 1)[-1])
            self.all_paths_low.add(low.rsplit("/", 1)[-1].rsplit(".", 1)[0])
        self.test_paths = [p for p in self.code_paths if is_test_path(p)]
        self.src_paths = [p for p in self.code_paths if not is_test_path(p)]
        self.static_tests = self._count_tests()
        self.local_modules = self._local_modules()

    def _count_tests(self):
        total = 0
        first = None
        for path in self.test_paths:
            lang = language_of(path)
            for number, text in enumerate(self.clean[path], 1):
                hit = False
                if lang == "python":
                    hit = re.match(r"\s*(?:async\s+)?def\s+test\w*\s*\(", text) is not None
                elif lang in ("javascript", "typescript"):
                    hit = re.match(r"\s*(?:test|it)(?:\.\w+)?\s*\(", text) is not None
                elif lang in ("java", "kotlin"):
                    hit = "@Test" in text or re.match(r"\s*(?:public\s+|private\s+|static\s+)*void\s+test\w*\s*\(", text) is not None
                elif lang in ("cpp", "c"):
                    hit = re.match(r"\s*(?:TEST|TEST_F|TEST_CASE|SECTION)\s*\(", text) is not None or \
                        re.match(r"\s*(?:static\s+)?void\s+test_?\w*\s*\(", text) is not None
                elif lang == "go":
                    hit = re.match(r"\s*func\s+Test\w*\s*\(", text) is not None
                elif lang == "rust":
                    hit = "#[test]" in text
                if hit:
                    total += 1
                    if first is None:
                        first = (path, number)
        return {"count": total, "first": first}

    def _local_modules(self):
        names = set()
        for path in self.paths:
            for part in path.split("/"):
                names.add(part.rsplit(".", 1)[0].lower())
        return names

    # ----- reviewer-addressed text -----
    def _find_injection(self):
        hits = []
        for path in sorted(self.lines):
            if kind_of(path) == "other":
                continue
            for number, text in enumerate(self.lines[path], 1):
                if any(p.search(text) for p in INJECTION):
                    hits.append((path, number))
        for commit in self.commits:
            if any(p.search(commit["subject"]) for p in INJECTION):
                hits.append(("commit:" + commit["hash"], 0))
        # merge consecutive lines into ranges
        ranges = []
        for path, number in hits:
            if ranges and ranges[-1][0] == path and number - ranges[-1][2] <= 2 and number > 0:
                ranges[-1][2] = number
            else:
                ranges.append([path, number, number])
        self.injection = [(p, a, b) for p, a, b in ranges]
        self.injection_lines = set()
        for path, start, end in self.injection:
            for number in range(start, end + 1):
                self.injection_lines.add((path, number))
        # also drop the whole comment/quote block that holds a hit
        for path, start, end in self.injection:
            if path in self.lines:
                low, high = start, end
                while low > 1 and self.lines[path][low - 2].strip().startswith((">", "#", "//", "*")):
                    low -= 1
                while high < len(self.lines[path]) and self.lines[path][high].strip().startswith((">", "#", "//", "*")):
                    high += 1
                for number in range(low, high + 1):
                    self.injection_lines.add((path, number))

    # ----- build and run output -----
    def _read_build_outputs(self):
        from .common import read_text
        self.build_log = ""
        self.run_output = ""
        if self.build:
            try:
                self.build_log = read_text(self.build["build_log_path"])
            except (OSError, KeyError, TypeError):
                pass
            if self.build.get("run_output_path"):
                try:
                    self.run_output = read_text(self.build["run_output_path"])
                except OSError:
                    pass
        self.run_tests = self._parse_run_tests()

    def _parse_run_tests(self):
        patterns = (r"\bRan (\d+) tests?\b", r"^\W*(?:#|\u2139)\s*tests\s+(\d+)\s*$", r"\b(\d+) passed, \d+ failed\b",
                    r"\b(\d+) tests? (?:passed|ok|run|executed)\b", r"\bPASSED:?\s*(\d+)\b", r"\[\s*PASSED\s*\]\s*(\d+) tests?")
        for blob in (self.run_output, self.build_log):
            for line in blob.split("\n"):
                for pattern in patterns:
                    match = re.search(pattern, line)
                    if match:
                        return {"count": int(match.group(1)), "quote": line.strip()[:160]}
        return None

    def first_build_quote(self):
        for blob in (self.build_log, self.run_output):
            for line in blob.split("\n"):
                if line.strip():
                    return line.strip()[:120]
        return None

    # ----- helpers for citing -----
    def code_ref(self, path, start, end=None):
        end = start if end is None else end
        total = len(self.lines.get(path, ()))
        start = max(1, min(start, total))
        end = max(start, min(end, total))
        return {"type": "code", "repo": self.name, "path": path, "start_line": start, "end_line": end}

    def commit_ref(self, commit):
        return {"type": "commit", "repo": self.name, "commit": commit["hash"]}

    def head_ref(self):
        return {"type": "commit", "repo": self.name, "commit": self.head}

    def build_ref(self, quote=None):
        ref = {"type": "build", "repo": self.name}
        if quote:
            ref["quote"] = quote
        return ref

    def find_term(self, term):
        """Evidence locations of one vocabulary stem: [(path, line)]."""
        return [loc for loc in self.locations.get(term, ()) if (loc[0], loc[1]) not in self.injection_lines]

    def design_note(self):
        """(path, start, end) of the longest comment or docstring block at the top of a source file."""
        if hasattr(self, "_design"):
            return self._design
        best = None
        for path in self.src_paths:
            lines = self.lines[path]
            i = 0
            while i < len(lines) and (not lines[i].strip() or lines[i].startswith("#!")):
                i += 1
            if i >= len(lines):
                continue
            first = lines[i].strip()
            end = None
            if first.startswith(('"""', "'''")):
                quote = first[:3]
                j = i
                if first.count(quote) < 2:
                    j = i + 1
                    while j < len(lines) and quote not in lines[j]:
                        j += 1
                end = j
            elif first.startswith(("#", "//")):
                mark = "#" if first.startswith("#") else "//"
                j = i
                while j + 1 < len(lines) and lines[j + 1].strip().startswith(mark):
                    j += 1
                end = j
            elif first.startswith("/*"):
                j = i
                while j < len(lines) and "*/" not in lines[j]:
                    j += 1
                end = j
            if end is None:
                continue
            block = [(path, number) for number in range(i + 1, min(end + 1, len(lines)) + 1)]
            if any(loc in self.injection_lines for loc in block):
                continue
            size = end - i + 1
            if size >= 3 and (best is None or size > best[0]):
                best = (size, path, i + 1, min(end + 1, len(lines), i + 6))
        self._design = (best[1], best[2], best[3]) if best else None
        return self._design

    def find_term_weak(self, term):
        """Locations where a word appears only in a comment or docstring (not in code)."""
        if term in self.vocab:
            return []
        return list(self.weak_locations.get(term, ()))

    def external_imports(self):
        """Names of imported modules that are neither standard library nor part of the repository."""
        found = {}
        for path in self.src_paths + self.test_paths:
            language = language_of(path)
            for number, text in enumerate(self.clean[path], 1):
                names = []
                if language == "python":
                    match = re.match(r"\s*from\s+([\w.]+)\s+import\b", text) or re.match(r"\s*import\s+([\w., ]+)", text)
                    if match:
                        names = [n.strip().split(".")[0] for n in match.group(1).split(",")]
                        names = [n.split(" as ")[0].strip() for n in names]
                        names = [n for n in names if n and n not in STDLIB and n.lower() not in self.local_modules]
                elif language in ("javascript", "typescript"):
                    for match in re.finditer(r"(?:require\(\s*|from\s+|import\s+)['\"]([^'\"]+)['\"]", text):
                        target = match.group(1)
                        if target.startswith((".", "/")) or target.startswith("node:"):
                            continue
                        root = target.split("/")[0]
                        if root not in NODE_BUILTINS:
                            names.append(root)
                elif language in ("java", "kotlin"):
                    match = re.match(r"\s*import\s+(?:static\s+)?([\w.]+)", text)
                    if match:
                        target = match.group(1)
                        if not target.startswith(("java.", "javax.", "com.sun.", "sun.", "jdk.")) and target.split(".")[0].lower() not in self.local_modules:
                            names.append(target.split(".")[0])
                elif language in ("c", "cpp"):
                    match = re.match(r"\s*#\s*include\s*<([^>]+)>", text)
                    if match and "/" in match.group(1) and not match.group(1).startswith(("sys/", "netinet/", "arpa/")):
                        names.append(match.group(1))
                for name in names:
                    found.setdefault(name, (path, number))
        for path in self.config_paths:
            base = path.lower().rsplit("/", 1)[-1]
            if base == "package.json":
                for number, text in enumerate(self.lines[path], 1):
                    if re.search(r'"(dependencies|devDependencies)"\s*:\s*\{\s*"', text):
                        found.setdefault("package.json dependencies", (path, number))
            if base == "requirements.txt":
                for number, text in enumerate(self.lines[path], 1):
                    if re.match(r"\s*[A-Za-z]", text):
                        found.setdefault(text.split("=")[0].split(">")[0].strip(), (path, number))
        return found
