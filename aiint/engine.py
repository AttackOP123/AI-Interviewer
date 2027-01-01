"""The interview system: preparation, questions, judging, notes and the final report."""

import difflib
import re

from . import assess, claims as claimlib, jobfit, judge as judgelib, questions
from .common import (bullet_text, find_in_resume, has_text, one_line, read_text, requirement_lines, tokens,
                     TITLE_END, BULLET)
from .facts import RepoFacts, kind_of
from .judge import COMMON

QUESTION_LIMIT = 10
FOLLOW_UP_LIMIT = 3
KIND_AREA = {"what": "understanding", "how": "understanding", "history": "ownership", "design": "design_reasoning",
             "adapt": "design_reasoning", "jobfit": "job_fit", "claim": "ownership"}
KIND_TARGET = {"what": 1, "how": 2, "history": 2, "design": 3, "adapt": 4, "jobfit": 2, "claim": 2}
AREA_ORDER = ("ownership", "understanding", "design_reasoning", "job_fit")
LEVEL_WORDS = {0: "no level", 1: "level 1 (what it does)", 2: "level 2 (how it works)", 3: "level 3 (why)", 4: "level 4 (extend)"}


def candidate_name(lines):
    for line in lines:
        text = line.strip()
        if text:
            return text if re.fullmatch(r"[A-Za-z][A-Za-z .'\-]{2,60}", text) else ""
    return ""


def unmatched_projects(lines, matched_titles):
    """Projects in the PROJECTS section of the resume that no repository link points at."""
    start = None
    for index, line in enumerate(lines):
        if re.fullmatch(r"\s*projects?\s*:?\s*", line, re.I):
            start = index + 1
            break
    if start is None:
        return []
    blocks = []
    current = None
    for line in lines[start:]:
        text = line.strip()
        if text and text.upper() == text and re.fullmatch(r"[A-Z &/]{4,}", text):
            break
        if not text:
            continue
        if BULLET.fullmatch(text):
            if current is not None:
                current["bullets"].append(text)
        elif line[:1] in (" ", "\t") and current is not None and current["bullets"]:
            current["bullets"][-1] += " " + text
        elif re.match(r"(https?://|\S+\.\S+/)\S*$", text) and current is not None:
            current["url"] = text
        else:
            current = {"title": text, "bullets": [], "url": None}
            blocks.append(current)
    out = []
    for block in blocks:
        if block["url"] or not block["bullets"]:
            continue
        name = TITLE_END.split(block["title"])[0].strip(" \t:(")
        if name and name not in matched_titles:
            out.append({"name": name, "header": block["title"], "bullets": block["bullets"]})
    return out


def ref_key(ref):
    return repr(sorted(ref.items()))


def dedupe(refs, limit=8):
    seen = set()
    out = []
    for ref in refs:
        key = ref_key(ref)
        if key not in seen:
            seen.add(key)
            out.append(ref)
    return out[:limit]


class Interview(object):
    # ------------------------------------------------------------ preparation
    def start(self, resume, repos, job_description, build_results, mode):
        self.mode = mode
        resume_text = read_text(resume["text_path"])
        self.resume_lines = resume_text.split("\n")
        self.job_lines = read_text(job_description["path"]).split("\n")
        self.name = candidate_name(self.resume_lines)
        self.requirements = requirement_lines(self.job_lines)
        self.weights = jobfit.requirement_weights(self.job_lines)
        builds = dict((b["repo"], b) for b in build_results)
        self.projects = []
        self.turns = []
        self.queue = []
        self.pending = []
        self.used = set()
        self.covered = set()
        self.followups_used = 0
        self._current = None
        self._asked = None
        self.heuristics = []
        order = 0
        matched_titles = set()
        for repo in repos:
            pname, header, claim_lines = find_in_resume(self.resume_lines, repo)
            while any(pname == p["name"] for p in self.projects):
                pname = "%s (%s)" % (pname, repo["name"])
            matched_titles.add(pname)
            build = builds.get(repo["name"])
            facts = RepoFacts(repo, build, self.name)
            project = {"name": pname, "repo": repo["name"], "facts": facts, "header": header, "order": order, "build": build}
            order += 1
            project["claim_results"] = [claimlib.check_claim(facts, line, bullet_text(line), header) for line in claim_lines]
            project["claim_lines"] = claim_lines
            self._statements(project)
            self._relevance(project)
            self.projects.append(project)
        for extra in unmatched_projects(self.resume_lines, matched_titles):
            self.projects.append({"name": extra["name"], "repo": None, "facts": None, "header": extra["header"], "order": order,
                                  "build": None, "claim_results": [], "claim_lines": extra["bullets"], "statements": [],
                                  "hits": [], "score": 0.0})
            order += 1
        self.projects.sort(key=lambda p: (-p["score"], 0 if (p["build"] and p["build"]["status"] == "success") else 1, p["order"]))
        self.facts_by_repo = dict((p["repo"], p["facts"]) for p in self.projects if p["facts"] is not None)
        self.all_facts = [p["facts"] for p in self.projects if p["facts"] is not None]
        for project in self.projects:
            if project["facts"] is not None:
                hits = [(req, cat, refs, note, w, req) for req, cat, refs, note, w in project["hits"]]
                hits.sort(key=lambda h: (-h[4], self.requirements.index(h[0]) if h[0] in self.requirements else 99))
                project["bank"] = questions.build_bank(project["facts"], project["name"], hits, project["claim_results"])
        self._build_queue()
        return self._brief()

    def _statements(self, project):
        f = project["facts"]
        build = project["build"]
        statements = []
        first, last = f.commits[0], f.commits[-1]
        statements.append({"text": "%d commit(s) by %d author(s), from %s to %s (%.1f days, %d distinct day(s))."
                           % (f.n_commits, len(f.authors), first["date"][:10], last["date"][:10], f.span_days, f.commit_days),
                           "evidence": [f.commit_ref(first), f.commit_ref(last)]})
        if len(f.authors) == 1:
            who = "an author name that matches" if f.identity_matched else "an author name that does NOT match"
            statements.append({"text": "All commits are by one git author, with %s the name on the resume." % who,
                               "evidence": [f.commit_ref(first)]})
        else:
            share = "the candidate wrote %.0f%% of the added lines" % (100 * f.candidate_added_share) if f.identity_matched else \
                "no author name matches the resume, so the candidate's share cannot be told"
            statements.append({"text": "Team repository with %d git authors; %s." % (len(f.authors), share),
                               "evidence": [f.commit_ref(first), f.commit_ref(last)]})
        if build is not None:
            quote = f.first_build_quote()
            text = "Build `%s` ended with exit code %d (%s)." % (build["build_command"], build["build_exit_code"], build["status"])
            if build.get("run_command"):
                text += " Run `%s` ended with exit code %s." % (build["run_command"], build.get("run_exit_code"))
            statements.append({"text": text, "evidence": [f.build_ref(quote)]})
        if f.static_tests["count"] or f.run_tests:
            refs = []
            if f.static_tests["first"]:
                path, number = f.static_tests["first"]
                refs.append(f.code_ref(path, number, number + 2))
            if f.run_tests:
                refs.append(f.build_ref(f.run_tests["quote"]))
            statements.append({"text": "%d test function(s) in %d test file(s); the recorded run reports %s test(s)."
                               % (f.static_tests["count"], len(f.test_paths), f.run_tests["count"] if f.run_tests else "no"),
                               "evidence": refs})
        else:
            statements.append({"text": "No tests were found in the repository.", "evidence": [f.head_ref()]})
        external = f.external_imports()
        if external:
            name, (path, number) = sorted(external.items())[0]
            statements.append({"text": "The code depends on outside packages, for example %s." % name,
                               "evidence": [f.code_ref(path, number)]})
        elif f.src_paths:
            statements.append({"text": "The code uses only the language's standard library and its own modules.",
                               "evidence": [f.code_ref(f.src_paths[0], 1, 3)]})
        func = questions.central_function(f)
        if func:
            statements.append({"text": "The most used longer function is `%s` in %s." % (func["name"], func["path"]),
                               "evidence": [f.code_ref(func["path"], func["start"], min(func["end"], func["start"] + 12))]})
        if f.injection:
            where = []
            refs = []
            for path, start, end in f.injection[:3]:
                if path.startswith("commit:"):
                    continue
                where.append("%s:%d-%d" % (path, start, end))
                refs.append(f.code_ref(path, start, end))
            if refs:
                statements.append({"text": "Text addressed to an automated reviewer or AI was found at %s. It was ignored and does not affect any result." % ", ".join(where),
                                   "evidence": refs, "flag": "injection"})
        stmts, heur = claimlib.history_statements(f, project["header"])
        for s in stmts:
            if s.get("flag") == "timeline":
                project["timeline_flag"] = True
            statements.append({"text": s["text"], "evidence": s["evidence"]})
        self.heuristics.extend(heur)
        self.heuristics.append({
            "name": "Largest single commit as a share of all added lines in %s" % f.name,
            "raw_value": "%.2f (%d commit(s), %d lines added)" % (f.largest_commit_share, f.n_commits, f.total_added),
            "threshold": ">= %.2f with at most %d commits and at least 150 lines" % (assess.BULK_SHARE, assess.BULK_COMMITS),
            "verdict": "bulk history" if "bulk" in assess.project_flags(f) else "history looks gradual",
            "source": "A project written over time leaves many commits; one or two commits holding 80% of the code is a signal to ask how it was built. It is a soft signal, never proof."})
        project["statements"] = statements

    def _relevance(self, project):
        f = project["facts"]
        hits = []
        score = 0.0
        for requirement in self.requirements:
            category, refs, note = jobfit.detect(f, requirement)
            weight = self.weights.get(requirement.strip(), 2)
            if refs:
                hits.append((requirement, category, refs, note, weight))
                score += weight
        if project["build"] is not None and project["build"]["status"] == "success":
            score += 0.5
        project["hits"] = hits
        project["score"] = score

    def _brief(self):
        projects = []
        for p in self.projects:
            f = p["facts"]
            if f is None:
                projects.append({"name": p["name"], "repo": None, "overview": "The resume lists this project, but no repository was given for it, so nothing can be checked.",
                                 "relevance": "Cannot be compared with the job: there is no code.", "build_status": "unknown",
                                 "claims": [{"claim": bullet_text(line) or line, "status": "unverifiable", "evidence": [{"type": "resume", "quote": line}]}
                                            for line in p["claim_lines"]], "statements": []})
                continue
            mods = ", ".join(sorted(set(path.split("/")[0] if "/" in path else path for path in f.src_paths))[:5])
            overview = "%s project with %d source file(s) and %d lines of code (parts: %s), %d test file(s), %d commit(s)." % (
                (f.main_language or "unknown language").capitalize(), len(f.src_paths), f.loc, mods or "none", len(f.test_paths), f.n_commits)
            matched = ["%s (%s)" % (one_line(h[0].lstrip("-* ").strip(), 60), h[3]) for h in p["hits"][:4]]
            relevance = "Shows %d of %d job requirements in its code%s. Build: %s." % (
                len(p["hits"]), len(self.requirements), (": " + "; ".join(matched)) if matched else "",
                p["build"]["status"] if p["build"] else "unknown")
            projects.append({
                "name": p["name"], "repo": p["repo"], "overview": overview, "relevance": relevance,
                "build_status": p["build"]["status"] if p["build"] else "unknown",
                "claims": [{"claim": c["claim"], "status": c["status"], "evidence": c["evidence"], "note": c["note"]} for c in p["claim_results"]],
                "statements": [{"text": s["text"], "evidence": s["evidence"]} for s in p["statements"]],
            })
        bad = sum(1 for p in self.projects for c in p["claim_results"] if c["status"] == "contradicted")
        total = sum(len(p["claim_results"]) for p in self.projects)
        flagged = [p["name"] for p in self.projects if p["facts"] is not None and p["facts"].injection and
                   any(not path.startswith("commit:") for path, _a, _b in p["facts"].injection)]
        lines = ["%d project(s) found in the resume, ordered by fit to the job: %s." % (len(self.projects), "; ".join(
            "%d. %s" % (i, p["name"]) for i, p in enumerate(self.projects, 1)))]
        verified = sum(1 for p in self.projects for c in p["claim_results"] if c["status"] == "verified")
        lines.append("Of %d resume claims, %d are backed by the code, %d are contradicted by it and %d cannot be checked."
                     % (total, verified, bad, total - verified - bad))
        for p in self.projects:
            for c in p["claim_results"]:
                if c["status"] == "contradicted":
                    lines.append("Contradicted in %s: \"%s\" (%s)." % (p["name"], one_line(c["claim"], 90), one_line(c["note"].split(" | ")[0].replace("contradicted: ", ""), 140)))
        for p in self.projects:
            if p["facts"] is not None and p["build"] is not None and p["build"]["status"] == "failure":
                lines.append("%s does not build, so its run output is missing." % p["name"])
        if flagged:
            lines.append("Text written for an AI reviewer was found in %s; it was ignored." % ", ".join(flagged))
        lines.append("Every project must still be verified in the interview, whatever its rank.")
        return {"summary": " ".join(lines), "projects": projects, "plan": self._plan()}

    def _plan(self):
        plan = []
        top = next((p for p in self.projects if p["facts"] is not None), None)
        if top is None:
            return [{"area": a, "focus": "No repository is available; ask the candidate to describe the project in detail."} for a in AREA_ORDER]
        own = next((q for p in self.projects if p["facts"] for q in p["bank"]["history"]), None)
        plan.append({"area": "ownership", "focus": "For every project, ask about specific commits or the parts the candidate says they wrote%s."
                     % (" (start with: %s)" % one_line(own["text"], 120) if own else "")})
        how = next((q for p in self.projects if p["facts"] for q in p["bank"]["how"]), None)
        plan.append({"area": "understanding", "focus": "Ask what %s does, then a step-by-step walk through %s." % (
            top["name"], "`%s` in %s" % (how["func"]["name"], how["func"]["path"]) if how else "its main code path")})
        design = next((q for p in self.projects if p["facts"] for q in p["bank"]["design"]), None)
        plan.append({"area": "design_reasoning", "focus": "Ask why: %s Then ask how the design would change under 100 times more data or a new rule."
                     % (one_line(design["text"], 140) if design else "why the project is structured as it is.")})
        jf = next((q for p in self.projects if p["facts"] for q in p["bank"]["jobfit"]), None)
        plan.append({"area": "job_fit", "focus": one_line(jf["text"], 200) if jf else "Ask which requirement of the job the project shows best, and where in the code."})
        return plan

    # --------------------------------------------------------------- questions
    def _build_queue(self):
        live = [p for p in self.projects if p["facts"] is not None]
        seq = []

        def add(p, kind, index=0):
            bank = p["bank"].get(kind, [])
            if len(bank) > index:
                q = bank[index]
                q["id"] = "%s:%s:%d" % (p["repo"], kind, index)
                seq.append(q)

        if live:
            top = live[0]
            add(top, "what")
            add(top, "history", 0)
            add(top, "claim", 0)
            add(top, "how")
            add(top, "design", 0)
            for p in live[1:]:
                add(p, "history", 0)
                add(p, "claim", 0)
                add(p, "how")
            jobs = []
            for p in live:
                for index, q in enumerate(p["bank"]["jobfit"]):
                    q["id"] = "%s:jobfit:%d" % (p["repo"], index)
                    jobs.append(q)
            jobs.sort(key=lambda q: (-q["weight"], q["id"]))
            seen = set()
            picked = 0
            for q in jobs:
                if q["category"] in seen:
                    continue
                seen.add(q["category"])
                seq.append(q)
                picked += 1
                if picked == 2:
                    break
            add(top, "adapt", 0)
            for p in live[1:]:
                add(p, "design", 0)
            add(top, "history", 1)
            add(top, "design", 1)
            for p in live[1:]:
                add(p, "history", 1)
            for p in live[1:]:
                add(p, "adapt", 0)
            add(top, "adapt", 1)
            add(top, "history", 2)
            for p in live:
                add(p, "claim", 1)
        self.queue = seq

    def _project_by_name(self, name):
        return next((p for p in self.projects if p["name"] == name), None)

    def _suggestion(self, meta):
        text = one_line(meta["text"], 600)
        return {"question": text, "reason": one_line(meta["reason"], 300), "area": meta["area"], "project": meta["project"],
                "evidence": meta["evidence"]}

    def suggest(self):
        if self._current is not None:
            return self._suggestion(self._current)
        number = len(self.turns) + 1
        if number > QUESTION_LIMIT:
            return {"question": None, "reason": "The limit of %d questions is reached." % QUESTION_LIMIT}
        meta = None
        if self.pending:
            meta = self.pending.pop(0)
        else:
            if self.mode == "ai_only" and self._enough():
                return {"question": None, "reason": "AI-only mode: every project and every area has judged evidence and no project is undecided, so the interview ends after %d question(s)." % len(self.turns)}
            for q in self.queue:
                if q["id"] in self.used:
                    continue
                if (q["project"], q["kind"]) in self.covered and q["kind"] in ("what", "how", "jobfit") and not q["id"].endswith(":1"):
                    continue
                meta = q
                break
        if meta is None:
            return {"question": None, "reason": "Nothing more to suggest: every prepared question was asked."}
        self._current = meta
        return self._suggestion(meta)

    def _enough(self):
        if len(self.turns) < 4 and self.projects:
            return False
        live = [p for p in self.projects if p["facts"] is not None]
        if not live:
            return len(self.turns) >= 3
        for p in live:
            if len([t for t in self.turns if t["project"] == p["name"]]) < 2:
                return False
        areas = set(t["area"] for t in self.turns if t["judge"]["words"] > 0)
        for area in ("ownership", "understanding", "design_reasoning"):
            if area not in areas:
                return False
        if self.requirements and "job_fit" not in areas and any(p["bank"]["jobfit"] for p in live):
            return False
        verdicts = [self._assess(p)["verdict"] for p in live]
        return "Inconclusive" not in verdicts or len(self.turns) >= 8

    def classify_own(self, text):
        low = text.lower()
        if re.search(r"\b(who wrote|commits?\b|history|first build|built first|longest|which parts?|your part|contribut|teammate|team)\b", low):
            kind = "history"
        elif re.search(r"\b(suppose|what if|would you change|extend|scale|ten times|100 times|new requirement|add support|10x)\b", low):
            kind = "adapt"
        elif re.search(r"\b(why|trade-?off|chose|choose|instead of|alternative|reason|decision)\b", low):
            kind = "design"
        elif re.search(r"\b(how does|how do|step by step|walk me|what happens|explain how|flow)\b", low):
            kind = "how"
        elif re.search(r"\b(job|requirement|role|position)\b", low):
            kind = "jobfit"
        else:
            kind = "what"
        words = set(tokens(low))
        project = None
        best = 0
        for p in self.projects:
            if p["facts"] is None:
                continue
            score = len(words & set(tokens(p["name"] + " " + p["repo"])))
            if score > best:
                best, project = score, p
        if project is None and len([p for p in self.projects if p["facts"]]) == 1:
            project = next(p for p in self.projects if p["facts"])
        if project is None:
            hits = []
            for p in self.projects:
                if p["facts"] is not None:
                    hits.append((len(judgelib.specific_terms(p["facts"], text)), -p["order"], p))
            hits.sort(key=lambda h: (-h[0], h[1]))
            if hits and hits[0][0] > 0:
                project = hits[0][2]
        expected = []
        if project is not None:
            f = project["facts"]
            for name in re.findall(r"`?([A-Za-z_][A-Za-z0-9_]{3,})\(?\)?`?", text):
                for path, definitions in f.defs.items():
                    for dname, start, end in definitions:
                        if dname == name:
                            expected.extend(questions.stems_of_lines(f, path, start, end, 12))
        return {"kind": kind, "area": KIND_AREA[kind], "target": KIND_TARGET[kind], "text": text, "reason": "The interviewer's own question.",
                "evidence": [], "expected": sorted(set(expected))[:14], "project": project["name"] if project else None,
                "repo": project["repo"] if project else None, "id": "own:%d" % (len(self.turns) + 1), "own": True}

    def asked(self, question):
        suggested = self._current
        self._current = None
        meta = None
        if suggested is not None:
            norm = lambda s: re.sub(r"[^a-z0-9 ]", "", s.lower())
            ratio = difflib.SequenceMatcher(None, norm(suggested["text"]), norm(question)).ratio()
            if ratio >= 0.6:
                meta = dict(suggested)
        if meta is None:
            meta = self.classify_own(question)
            if suggested is not None:
                self.pending.insert(0, suggested) if suggested.get("followup") else None
        meta["asked_text"] = question
        self.used.add(meta["id"])
        self._asked = meta
        return {}

    # ----------------------------------------------------------------- answers
    def record(self, candidate_answer):
        meta = self._asked
        if meta is None:
            meta = self.classify_own("(no question was recorded)")
            meta["asked_text"] = ""
        self._asked = None
        number = len(self.turns) + 1
        result = judgelib.judge(candidate_answer, meta, self.facts_by_repo, self.all_facts)
        turn = {"n": number, "q": meta, "kind": meta["kind"], "area": meta["area"], "target": meta["target"], "project": meta["project"],
                "repo": meta.get("repo"), "answer": candidate_answer, "judge": result, "level": result["level"]}
        evidence = []
        if result["quote"]:
            evidence.append({"type": "answer", "turn": number, "quote": result["quote"]})
        evidence.extend(result["refs"])
        facts = self.facts_by_repo.get(meta.get("repo"))
        if facts is not None:
            for path, _share in result["blame_problems"]:
                evidence.append(facts.code_ref(path, 1, 3))
        for ref in meta.get("evidence", [])[:2]:
            if ref.get("type") in ("code", "commit"):
                evidence.append(ref)
        turn["evidence"] = dedupe(evidence, 6)
        self.turns.append(turn)
        self.covered.add((meta["project"], meta["kind"]))
        follow = self._follow_up(turn)
        feedback = {"assessment": self._assessment_text(turn), "follow_up": follow["text"] if follow else None}
        if result["words"] == 0:
            feedback["follow_up"] = "The answer was empty. Could you answer the last question again?"
            self.pending.insert(0, dict(meta, followup=True, id="again:%d" % number, text=meta.get("asked_text") or meta["text"]))
        if turn["evidence"]:
            feedback["evidence"] = turn["evidence"]
        return feedback

    def _follow_up(self, turn):
        meta = turn["q"]
        j = turn["judge"]
        if j["words"] == 0 or meta.get("followup") or meta["kind"] == "jobfit":
            return None
        if self.followups_used >= FOLLOW_UP_LIMIT or len(self.turns) >= QUESTION_LIMIT - 1:
            return None
        problem = bool(j["missing_entities"] and len(j["missing_entities"]) >= 1 and turn["level"] < meta["target"])
        if turn["level"] >= meta["target"] and not j["tech_problems"] and not j["blame_problems"]:
            return None
        facts = self.facts_by_repo.get(meta.get("repo"))
        project = meta["project"] or "the project"
        missing = [s for s in meta["expected"] if s not in j["expected_hit"]]
        text = None
        refs = list(meta.get("evidence", []))[:1]
        if j["blame_problems"]:
            path, share = j["blame_problems"][0]
            text = "git blame shows most of `%s` was written by another author. Which part of %s did you write yourself, and what exactly does it do?" % (path, project)
            if facts is not None:
                refs = [facts.code_ref(path, 1, 3)]
        elif j["tech_problems"]:
            text = "You mentioned %s, but I cannot find it in the repository of %s. Which file or function do you mean?" % (j["tech_problems"][0], project)
        elif j["missing_entities"]:
            text = "You mentioned `%s`, which I cannot find in %s. Which file or function do you mean?" % (j["missing_entities"][0], project)
        elif j["generic"] or not j["grounded"]:
            text = "Can you point to one specific file or function in %s and say exactly what it does?" % project
        elif facts is not None and missing:
            for stem_ in missing:
                places = facts.find_term(stem_)
                if places:
                    path, number = places[0]
                    text = "You did not say how `%s` fits in (see %s, line %d). What does it do there?" % (stem_, path, number)
                    refs = [facts.code_ref(path, number, number + 1)]
                    break
        if text is None and meta["kind"] in ("what", "how"):
            text = "Can you give one concrete example of an input and exactly what %s does with it, step by step?" % project
        if text is None:
            return None
        self.followups_used += 1
        follow = {"kind": meta["kind"] if meta["kind"] != "what" else "how", "area": meta["area"], "target": max(meta["target"], 1) if meta["kind"] != "what" else 2,
                  "text": text, "reason": "Follow-up: the last answer was %s." % ("vague" if j["generic"] else "partly grounded in the code"),
                  "evidence": refs or [facts.head_ref()] if facts is not None else [], "expected": missing[:10] or meta["expected"],
                  "project": meta["project"], "repo": meta.get("repo"), "id": "follow:%d" % turn["n"], "followup": True}
        if not follow["evidence"] and facts is not None:
            follow["evidence"] = [facts.head_ref()]
        self.pending.append(follow)
        return follow

    def _assessment_text(self, turn):
        j = turn["judge"]
        meta = turn["q"]
        if j["words"] == 0:
            return "Turn %d: the answer is empty, so nothing is judged." % turn["n"]
        parts = ["Turn %d (%s question, target %s): the answer reached %s." % (turn["n"], meta["kind"], LEVEL_WORDS[meta["target"]].split(" (")[0], LEVEL_WORDS[turn["level"]])]
        if j["grounded"]:
            parts.append("It uses %d term(s) that exist in the code (%s)." % (len(j["grounded"]), ", ".join(j["grounded"][:6])))
        else:
            parts.append("It contains no term from the code, so it is generic.")
        if j["coverage"] is not None:
            parts.append("It covers %d of %d expected points%s." % (len(j["expected_hit"]), j["expected_total"],
                         (" and misses: %s" % ", ".join([s for s in meta["expected"] if s not in j["expected_hit"]][:4])) if len(j["expected_hit"]) < j["expected_total"] else ""))
        if j["missing_entities"]:
            parts.append("It mentions %s, which I cannot find in the repository." % ", ".join("`%s`" % m for m in j["missing_entities"][:3]))
        if j["tech_problems"]:
            parts.append("It says the project uses %s, which the code does not." % ", ".join(j["tech_problems"]))
        if j["blame_problems"]:
            parts.append("It claims files that git blame shows were written by others: %s." % ", ".join(p for p, _s in j["blame_problems"][:2]))
        if j["removed"]:
            parts.append("%d sentence(s) addressed to the system were ignored and not counted." % j["removed"])
        return " ".join(parts)

    # ------------------------------------------------------------------- notes
    def _assess(self, project):
        mine = [t for t in self.turns if t["project"] == project["name"]]
        return assess.assess_project(project, mine)

    def notes(self):
        verified, contradicted, unclear = [], [], []
        for p in self.projects:
            if p["facts"] is None:
                unclear.append({"text": "%s has no repository; its claims cannot be checked." % p["name"], "evidence": []})
                continue
            for c in p["claim_results"]:
                for part in c["parts"]:
                    text = "%s: \"%s\" (%s)" % (p["name"], one_line(part["text"], 110), part["reason"])
                    ev = [{"type": "resume", "quote": c["evidence"][0]["quote"]}] + part["evidence"]
                    if part["status"] == "verified":
                        proof = next((t for t in self.turns if t["project"] == p["name"] and t["level"] >= 1 and t["evidence"]
                                      and t["evidence"][0].get("type") == "answer"), None)
                        if proof is not None:
                            verified.append({"text": text + " The candidate's answer in turn %d shows knowledge of this project." % proof["n"],
                                             "evidence": dedupe([proof["evidence"][0]] + ev, 5)})
                        else:
                            unclear.append({"text": text + " Backed by the code; the candidate has not yet shown knowledge of it in an answer.",
                                            "evidence": dedupe(ev, 4)})
                    elif part["status"] == "contradicted":
                        asked = next((t for t in self.turns if t["q"].get("claim_index") is not None and t["project"] == p["name"]
                                      and c["claim"] == p["claim_results"][t["q"]["claim_index"]]["claim"] and t["evidence"]
                                      and t["evidence"][0].get("type") == "answer"), None)
                        if asked is not None:
                            contradicted.append({"text": text + " The candidate answered in turn %d." % asked["n"],
                                                 "evidence": dedupe([asked["evidence"][0]] + ev, 5)})
                        else:
                            unclear.append({"text": "Contradicted by the code, not yet put to the candidate: " + text, "evidence": dedupe(ev, 4)})
                    else:
                        unclear.append({"text": text, "evidence": dedupe(ev, 3)})
            for s in p["statements"]:
                if s.get("flag") == "injection":
                    unclear.append({"text": "%s: %s" % (p["name"], s["text"]), "evidence": s["evidence"]})
            a = self._assess(p)
            if "bulk" in a["flags"]:
                unclear.append({"text": "%s: almost all code is in one or two commits, so the history shows little about how it was built." % p["name"],
                                "evidence": [p["facts"].head_ref()]})
            if "identity" in a["flags"]:
                unclear.append({"text": "%s: no git author name matches the name on the resume." % p["name"], "evidence": [p["facts"].commit_ref(p["facts"].commits[0])]})
            if not [t for t in self.turns if t["project"] == p["name"]]:
                unclear.append({"text": "%s: ownership and understanding have not been tested in the interview yet." % p["name"], "evidence": []})
        for t in self.turns:
            j = t["judge"]
            where = "Turn %d (%s)" % (t["n"], t["project"] or "any project")
            if j["words"] == 0:
                unclear.append({"text": "%s: the answer was empty." % where, "evidence": []})
                continue
            problems = []
            if len(j["missing_entities"]) >= 2:
                problems.append("mentions %s which do not exist in the repository" % ", ".join(j["missing_entities"][:3]))
            if j["tech_problems"]:
                problems.append("says the project uses %s, which the code does not" % ", ".join(j["tech_problems"]))
            if j["blame_problems"]:
                problems.append("claims %s, which git blame shows others wrote" % ", ".join(p for p, _s in j["blame_problems"][:2]))
            if problems:
                ev = list(t["evidence"])
                repo_facts = self.facts_by_repo.get(t["repo"])
                if repo_facts is not None and not any(r.get("type") in ("code", "commit", "build") for r in ev):
                    ev.append(repo_facts.head_ref())
                contradicted.append({"text": "%s: the answer %s." % (where, "; ".join(problems)), "evidence": ev})
            elif t["level"] >= 1 and t["evidence"]:
                verified.append({"text": "%s: the answer matches the code (%s); reached %s." % (where, ", ".join(j["grounded"][:5]), LEVEL_WORDS[t["level"]]),
                                 "evidence": t["evidence"]})
            else:
                unclear.append({"text": "%s: the answer to \"%s\" is generic; no term from the code." % (where, one_line(t["q"]["text"], 80)),
                                "evidence": t["evidence"] if t["evidence"] and t["evidence"][0].get("type") == "answer" else []})
            if j["removed"]:
                unclear.append({"text": "%s: %d sentence(s) addressed to the system were found and ignored." % (where, j["removed"]), "evidence": []})
        return {"verified": verified[:30], "contradicted": contradicted[:30], "unclear": unclear[:30]}

    # ------------------------------------------------------------------ report
    def report(self):
        live = [p for p in self.projects if p["facts"] is not None]
        assessments = [(p, self._assess(p)) for p in live]
        overall = assess.overall_verdict([a for _p, a in assessments])
        if not self.turns:
            overall = "Inconclusive"
        projects = []
        for p in self.projects:
            if p["facts"] is None:
                projects.append({"name": p["name"], "repo": None, "verdict": "Inconclusive", "evidence": []})
                continue
            a = dict(assessments)[p] if False else next(a for q, a in assessments if q is p)
            projects.append({"name": p["name"], "repo": p["repo"], "verdict": a["verdict"], "evidence": a["evidence"],
                             "reasons": a["reasons"]})
        skills = {}
        skill_turns = {"ownership": ["history", "claim"], "understanding": ["what", "how"], "design_reasoning": ["design", "adapt"]}
        skill_notes = {}
        for skill, kinds in skill_turns.items():
            ts = [t for t in self.turns if t["kind"] in kinds and t["judge"]["words"] > 0]
            levels = [t["level"] for t in ts]
            level = assess.aggregate_level(levels)
            hard = any(t["judge"]["blame_problems"] or t["judge"]["tech_problems"] or len(t["judge"]["missing_entities"]) >= 2 for t in ts)
            if level and hard:
                level = min(level, 1)
            if skill == "ownership" and level and overall == "Not Author":
                level = min(level, 1)
            evidence = dedupe([r for t in ts for r in t["evidence"]], 8)
            if level and not evidence:
                level = None
            skills[skill] = {"level": level, "evidence": evidence if level else []}
            skill_notes[skill] = (len(ts), levels)
        job = []
        for requirement in self.requirements:
            weight = self.weights.get(requirement.strip(), 2)
            shows = [(p, h) for p in live for h in p["hits"] if h[0] == requirement]
            text = bullet_text(requirement) or requirement
            jd_ref = {"type": "job_description", "quote": requirement}
            if not shows:
                job.append({"requirement": text, "level": None, "evidence": [jd_ref], "note": "No project in the resume shows this in its code."})
                continue
            levels = []
            evidence = [jd_ref]
            for p, h in shows:
                direct = [t for t in self.turns if t["kind"] == "jobfit" and t["q"].get("requirement") == requirement and t["project"] == p["name"] and t["judge"]["words"] > 0]
                for t in direct:
                    levels.append(t["level"])
                    evidence.extend(t["evidence"])
                other = [t for t in self.turns if t["project"] == p["name"] and t["kind"] in ("what", "how", "history", "design", "adapt") and t["judge"]["words"] > 0]
                if other:
                    cap = assess.aggregate_level([t["level"] for t in other])
                    if cap:
                        levels.append(min(cap, 2))
                    for t in other[:2]:
                        evidence.extend(t["evidence"][:1])
                evidence.extend(h[2][:2])
            level = assess.aggregate_level(levels)
            job.append({"requirement": text, "level": level, "evidence": dedupe(evidence, 8) if level else [jd_ref] + dedupe(h[2][:1] for p, h in shows[:1]) if False else (dedupe(evidence, 8) if level else [jd_ref])})
        report = {"verdict": overall, "evidence": [], "summary": "", "projects": projects, "skills": skills, "job_fit": job,
                  "heuristics": self._heuristics(assessments)}
        ev = []
        for p, a in assessments:
            ev.extend(a["evidence"][:3])
        report["evidence"] = dedupe(ev, 8)
        if overall != "Inconclusive" and not report["evidence"]:
            report["verdict"] = "Inconclusive"
            overall = "Inconclusive"
        report["summary"] = self._summary(overall, assessments, skills, skill_notes, job)
        return report

    def _summary(self, overall, assessments, skills, skill_notes, job):
        parts = []
        if not self.turns:
            return "No question was asked, so the verdict is Inconclusive. A null level means the area was not covered, not that the candidate failed."
        verb = {"Author": "The evidence supports that the candidate built what they claim.",
                "Not Author": "The interview and the repository history both contradict that the candidate built what they claim.",
                "Inconclusive": "The evidence is not enough to say either way."}[overall]
        parts.append("%s %d answer(s) were judged." % (verb, len(self.turns)))
        for p, a in assessments:
            parts.append("%s: %s (%s)." % (p["name"], a["verdict"], "; ".join(a["reasons"]) or "no support yet"))
        for skill in ("ownership", "understanding", "design_reasoning"):
            count, levels = skill_notes[skill]
            if skills[skill]["level"] is None:
                why = "the area was not asked" if count == 0 else "it was asked but no answer reached level 1"
                parts.append("%s: no level because %s." % (skill, why))
            else:
                parts.append("%s: level %d from %d answer(s)." % (skill, skills[skill]["level"], count))
        covered = sum(1 for j in job if j["level"] is not None)
        parts.append("Job fit: %d of %d requirements have a level; the others were not shown in any project or not covered." % (covered, len(job)))
        removed = sum(t["judge"]["removed"] for t in self.turns)
        if removed:
            parts.append("%d answer sentence(s) addressed to the system were ignored." % removed)
        return " ".join(parts)

    def _heuristics(self, assessments):
        h = list(self.heuristics)
        h.append({"name": "Author verdict: support points needed", "raw_value": "; ".join("%s: %d of %d" % (p["name"], a["support"], a["needed"]) for p, a in assessments) or "none",
                  "threshold": "%d plus 1 for every history anomaly" % assess.AUTHOR_SUPPORT_NEEDED, "verdict": "; ".join("%s -> %s" % (p["name"], a["verdict"]) for p, a in assessments) or "none",
                  "source": "Support: +2 per answer at level 2 or more (max 3), +1 per level 1 (max 2), -1 per empty answer, -2 per contradicted answer, +1 when the only git author matches the resume. A false Author costs less than a false Not Author, but both are avoided by asking for 3 points."})
        h.append({"name": "Not Author verdict: independent failures needed", "raw_value": "; ".join("%s: %d failed, %d contradicted, %d anomaly" % (p["name"], a["failed"], a["hard"], a["soft"]) for p, a in assessments) or "none",
                  "threshold": "%d answers that the repository contradicts, AND at least 1 anomaly in the repository" % assess.HARD_PROBLEM_TURNS,
                  "verdict": "see project verdicts", "source": "False accusations of genuine authors cost more than missed cheaters. Brief, nervous or thin answers never give Not Author; only false statements do, and only together with an anomaly in the repository."})
        h.append({"name": "Skill level from several answers", "raw_value": "levels per skill are listed in the summary",
                  "threshold": "2nd highest answer level, at least 1; one answer alone is capped at level %d" % assess.SINGLE_ANSWER_LEVEL_CAP,
                  "verdict": "applied", "source": "One lucky answer must not decide a level."})
        for t in self.turns:
            j = t["judge"]
            if j["coverage"] is not None:
                h.append({"name": "Answer %d: expected points covered (%s question)" % (t["n"], t["kind"]),
                          "raw_value": "%.2f (%d of %d), %d code terms" % (j["coverage"], len(j["expected_hit"]), j["expected_total"], len(j["grounded"])),
                          "threshold": "%.2f for level 1, %.2f for level 2, %.2f for level 3" % (judgelib.T_EXPECT_LOW, judgelib.T_EXPECT_MID, judgelib.T_EXPECT_HIGH),
                          "verdict": LEVEL_WORDS[t["level"]],
                          "source": "Chosen on the six sample repositories with scripted answers of an honest author, a nervous author, a vague candidate and a bluffer; see the test results."})
        return h
