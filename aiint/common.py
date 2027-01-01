"""Shared helpers: file reading, git access, text parsing and tokenising.

Everything here is deterministic and uses only the standard library.
"""

import re
import subprocess

BULLET = re.compile(r"[-*\u2022][ \t]+(\S.*)")
HEADING = re.compile(r"(#+)[ \t]+(\S.*)")
TITLE_END = re.compile(r"\s+[-|\u2013\u2014]+(?:\s+|$)")

STOPWORDS = frozenset("""
a an the and or but if then else for from with without into onto over under about as at by in of on to up
is are was were be been being am do does did done doing have has had having it its this that these those
i me my mine we our you your he she they them their what which who whom whose when where why how
not no nor so than too very can could should would will shall may might must just also only own
use used using uses make made makes making get got gets take takes took yes yeah okay
there here each every any some all more most other such same both few many much one two three
because while after before again further once during through between above below out off
""".split())


def read_text(path):
    with open(path, "rb") as handle:
        return handle.read().decode("utf-8", "replace")


def has_text(value):
    return re.search(r"\S", value) is not None


def git(repo_path, *args):
    done = subprocess.run(
        ["git", "-c", "safe.directory=*", "-C", repo_path] + list(args),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if done.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (args[0], done.stderr.decode("utf-8", "replace").strip()))
    return done.stdout


def regular_files(repo_path):
    paths = []
    for entry in git(repo_path, "ls-tree", "-r", "-z", "main").split(b"\0"):
        meta, _tab, name = entry.partition(b"\t")
        if meta.split(b" ")[0] in (b"100644", b"100755"):
            try:
                paths.append(name.decode("utf-8"))
            except UnicodeDecodeError:
                pass
    return paths


def file_lines(repo_path, path):
    """Lines of a file on main, split at the byte newline only (as the harness does)."""
    raw = git(repo_path, "cat-file", "blob", "main:" + path)
    lines = raw.decode("utf-8", "replace").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def bullet_text(line):
    match = BULLET.fullmatch(line.strip())
    return match.group(1) if match else None


def bullet_items(lines):
    items = []
    wrapped = False
    for line in lines:
        if bullet_text(line) is not None:
            items.append(line.strip())
            wrapped = True
        elif wrapped and line[:1] in (" ", "\t") and has_text(line):
            items[-1] += " " + line.strip()
        else:
            wrapped = False
    return items


def requirement_lines(job_lines):
    section = []
    level = None
    has_section = False
    for line in job_lines:
        heading = HEADING.fullmatch(line.strip())
        if heading is not None:
            if level is not None and len(heading.group(1)) <= level:
                level = None
            if level is None and heading.group(2).lower().startswith("requirements"):
                level = len(heading.group(1))
                has_section = True
            section.append("")
        elif level is not None:
            section.append(line)
    return bullet_items(section if has_section else job_lines)


def find_in_resume(resume_lines, repo):
    """Project name, header lines and claim bullets for a repository, found through its link."""
    link = re.compile(re.escape(repo["url"]) + r"(?![\w-])")
    for index, line in enumerate(resume_lines):
        match = link.search(line)
        if match is None:
            continue
        title = line[:match.start()].strip()
        if not title and index > 0:
            title = resume_lines[index - 1].strip()
        name = TITLE_END.split(title)[0].strip(" \t:(")
        header = title
        below = []
        for following in resume_lines[index + 1:]:
            wrapped = below and following[:1] in (" ", "\t") and has_text(following)
            if bullet_text(following) is None and not wrapped:
                break
            below.append(following)
        return (name or repo["name"]), header, bullet_items(below)
    return repo["name"], "", []


# ---------- tokens ----------

WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*")


def split_identifier(word):
    """snake_case and camelCase to lower case parts."""
    parts = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", word).replace("_", " ").split()
    return [part.lower() for part in parts if part]


def stem(word):
    word = word.lower()
    for suffix in ("ations", "ation", "ings", "ing", "ies", "ied", "ers", "er", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            if suffix in ("ies", "ied"):
                return word[: -len(suffix)] + "y"
            return word[: -len(suffix)]
    return word


def tokens(text, keep_stop=False):
    """Lower case word stems of a text, identifiers split into parts."""
    found = []
    for word in WORD.findall(text):
        for part in split_identifier(word):
            if len(part) < 3 and not part.isdigit():
                continue
            if not keep_stop and part in STOPWORDS:
                continue
            found.append(stem(part))
    return found


def one_line(text, limit=220):
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."
