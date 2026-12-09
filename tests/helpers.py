"""Shared offline fixtures: build a fully split + reviewed round in a temp dir (fake backend)."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from soulproof import cli, generate, review, scenarios, score  # noqa: E402
from soulproof.common import read_json, read_jsonl, write_jsonl  # noqa: E402

PERSONA = "# test persona\nShort, casual. No lists. No promises about reminders or memory.\n"
BRIEF = "A casual study-chat character. Cannot send reminders or remember chats.\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="soulproof-test-")
        self.W = os.path.join(self.tmp, "w")
        os.makedirs(self.W)
        with open(os.path.join(self.W, "persona.md"), "w") as f:
            f.write(PERSONA)
        with open(os.path.join(self.W, "brief.md"), "w") as f:
            f.write(BRIEF)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def init(self, lang="ko", seed=7, **kw):
        return scenarios.init(self.W, lang, seed, **kw)

    def gen(self, rnd="r1", holdout=20, final=False, **cfg):
        cfg.setdefault("backend", "fake")
        return generate.generate(self.W, rnd, generate.Cfg(**cfg), holdout=holdout, final=final, log=None)

    def make_round(self, rnd="r1", families=("claude", "codex"), profiles=None, init=True, **gen):
        if init and not os.path.exists(os.path.join(self.W, "lock.json")):
            self.init()
        self.gen(rnd, **gen)
        review.split(self.W, rnd, list(families))
        review.review(self.W, rnd, "fake", fake_profiles=profiles or {}, log=None)
        return os.path.join(self.W, rnd)

    def score(self, rnd="r1", **kw):
        return score.score(self.W, rnd, **kw)

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def edit_verdicts(self, rnd, fn):
        """fn(reviewer, sample_id_or_trap, verdict) -> verdict; rewrites each verdicts.jsonl."""
        R = os.path.join(self.W, rnd)
        idmap = read_json(os.path.join(R, "private", "idmap.json"))
        for name, m in idmap.items():
            p = os.path.join(R, "reviewers", name, "verdicts.jsonl")
            write_jsonl(p, [fn(name, m[v["id"]], v) for v in read_jsonl(p)])

    def parts(self, rnd):
        return {s["id"]: s["part"] for s in read_jsonl(os.path.join(self.W, rnd, "samples.jsonl"))}


def sh_script(tmp, name, body):
    """Write a python script used as a cmd backend / reviewer agent; returns a shell command."""
    p = os.path.join(tmp, name)
    with open(p, "w") as f:
        f.write(body)
    return "%s %s" % (sys.executable, p)


__all__ = ["Base", "sh_script", "read_json", "read_jsonl", "write_jsonl", "json", "os"]
