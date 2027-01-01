"""AI Interviewer for the harness: seven methods, standard library only, no model."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from aiint.engine import Interview  # noqa: E402
from aiint.rank import rank_candidates  # noqa: E402


class MyCopilot(object):
    def __init__(self):
        self._interview = Interview()

    def start(self, resume, repos, job_description, build_results, mode):
        return self._interview.start(resume, repos, job_description, build_results, mode)

    def suggest(self):
        return self._interview.suggest()

    def asked(self, question):
        return self._interview.asked(question)

    def record(self, candidate_answer):
        return self._interview.record(candidate_answer)

    def notes(self):
        return self._interview.notes()

    def report(self):
        return self._interview.report()

    def rank(self, job_description, reports):
        return rank_candidates(job_description, reports)
