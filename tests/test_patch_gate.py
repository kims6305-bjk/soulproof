import os
import shutil
import subprocess
import time
import unittest

from helpers import Base, json, read_json
from soulproof import generate, review
from soulproof.common import read_text, sha_file, write_text

# fake patcher: reads the instruction, edits one persona file, leaves notes and a dir listing
PATCHER = ("cat > /dev/null; echo 'Replies stay under two sentences.' >> persona/%s; "
           "ls > CHANGES.md; echo 'brief lacks: no reminders' > BRIEF-NOTE.md")


class PatchTests(Base):
    def setUp(self):
        Base.setUp(self)
        self.make_round()
        self.score()
        self.src = os.path.join(self.W, "persona.md")
        self.out = os.path.join(self.tmp, "cand1")

    def test_patch_writes_candidate_diff_notes_and_keeps_original(self):
        before = sha_file(self.src)
        code, out, err = self.cli("patch", self.W, "r1", "--persona", self.src, "--out", self.out + "/",
                                  "--cmd", PATCHER % "persona.md", "--patcher-family", "claude")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sha_file(self.src), before)
        self.assertEqual(os.listdir(self.out), ["persona.md"])  # no notes inside the persona dir
        self.assertTrue(read_text(os.path.join(self.out, "persona.md")).endswith("under two sentences.\n"))
        diff = read_text(self.out + ".diff")
        self.assertIn("--- a/persona.md", diff)
        self.assertIn("+Replies stay under two sentences.", diff)
        notes = self.out + ".notes"
        self.assertIn("no reminders", read_text(os.path.join(notes, "BRIEF-NOTE.md")))
        # the patcher's dir held only the persona, the report, the brief and the instruction
        self.assertEqual(read_text(os.path.join(notes, "CHANGES.md")).split(),
                         ["CHANGES.md", "PATCH.md", "brief.md", "patterns.md", "persona", "report.md"])
        pj = read_json(os.path.join(notes, "patch.json"))
        self.assertEqual(pj["changed"], ["persona.md"])
        self.assertEqual(pj["source_sha256"]["persona.md"], before)
        self.assertEqual(pj["candidate_sha256"]["persona.md"], sha_file(os.path.join(self.out, "persona.md")))
        self.assertNotEqual(pj["source_bundle_sha256"], pj["candidate_bundle_sha256"])
        self.assertIn("patcher family claude is also a reviewer family", err)
        # a second run never overwrites an existing candidate
        code, _, err = self.cli("patch", self.W, "r1", "--persona", self.src, "--out", self.out,
                                "--cmd", PATCHER % "persona.md")
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)

    def test_patch_passes_history_and_flags_a_rewrite(self):
        hist = os.path.join(self.tmp, "HIST.md")
        write_text(hist, "c1: rejected\n")
        # patcher copies HISTORY.md into its notes (proves it saw it) and rewrites the whole persona
        cmd = "cp HISTORY.md CHANGES.md && printf 'all new\\n' > persona/persona.md"
        code, out, err = self.cli("patch", self.W, "r1", "--persona", self.src, "--out", self.out,
                                  "--cmd", cmd, "--history", hist)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(read_text(os.path.join(self.out + ".notes", "CHANGES.md")), "c1: rejected\n")
        self.assertIn("REWRITE: only 0% of the original lines kept", err)
        self.assertEqual(read_json(os.path.join(self.out + ".notes", "patch.json"))["lines_kept"], 0)

    def test_patch_refuses_out_equal_to_original(self):
        d = os.path.join(self.W, "r1", "persona")
        for src, out in ((self.src, self.src), (d, d), (d, os.path.join(d, "cand"))):
            code, _, err = self.cli("patch", self.W, "r1", "--persona", src, "--out", out, "--cmd", "true")
            self.assertEqual(code, 2)
            self.assertIn("never overwrites", err)

    def test_patch_without_change_or_with_failing_patcher_writes_no_candidate(self):
        code, out, _ = self.cli("patch", self.W, "r1", "--persona", self.src, "--out", self.out,
                                "--cmd", "cat > /dev/null; echo nothing to change > CHANGES.md",
                                "--patcher-family", "gemini")
        self.assertEqual(code, 10, out)
        self.assertFalse(os.path.exists(self.out))
        self.assertFalse(os.path.exists(self.out + ".diff"))
        self.assertEqual(read_json(os.path.join(self.out + ".notes", "patch.json"))["warnings"], [])
        code, _, err = self.cli("patch", self.W, "r1", "--persona", self.src, "--out", self.out,
                                "--cmd", "echo x >> persona/persona.md; exit 3")
        self.assertEqual(code, 2)
        self.assertIn("patcher exit 3", err)
        self.assertFalse(os.path.exists(self.out))

    def test_demo_still_runs_and_its_bundle_can_be_patched(self):
        W = os.path.join(self.tmp, "demo")
        self.assertEqual(self.cli("demo", "--out", W)[0], 0)
        src, out = os.path.join(W, "persona"), os.path.join(self.tmp, "democand")
        code, stdout, err = self.cli("patch", W, "r1", "--persona", src, "--out", out,
                                     "--cmd", PATCHER % "SOUL.md", "--patcher-family", "gemini")
        self.assertEqual(code, 0, stdout + err)
        self.assertEqual(sorted(os.listdir(out)), ["AGENTS.md", "SOUL.md"])
        self.assertEqual(sha_file(os.path.join(out, "AGENTS.md")), sha_file(os.path.join(src, "AGENTS.md")))
        self.assertNotEqual(sha_file(os.path.join(out, "SOUL.md")), sha_file(os.path.join(src, "SOUL.md")))
        self.assertEqual(err, "")


class GateTests(Base):
    RULE = {"baseline": ["r1", "r3"], "candidate": ["r2", "r4"],
            "require": {"gate": "FAIL", "max_hard_violations": 0, "min_core_gain_pt": 10, "max_p": 0.05}}

    def prereg(self, rule=None, age=-3600):
        p = os.path.join(self.tmp, "prereg.json")
        write_text(p, json.dumps(rule or self.RULE))
        t = time.time() + age
        os.utime(p, (t, t))
        return p

    def arms(self, base_human="meh"):
        """r1,r3 = baseline persona, r2,r4 = candidate persona, alternated; core verdicts forced."""
        self.init()
        cand = os.path.join(self.tmp, "cand.md")
        write_text(cand, "# candidate persona\nShort. Says what it cannot do.\n")
        for rnd in ("r1", "r2", "r3", "r4"):
            human = base_human if rnd in ("r1", "r3") else "pass"
            generate.generate(self.W, rnd, generate.Cfg(), holdout=0, log=None,
                              persona=[cand] if rnd in ("r2", "r4") else None)
            review.split(self.W, rnd, ["claude", "codex"])
            review.review(self.W, rnd, "fake", log=None)
            self.edit_verdicts(rnd, lambda name, sid, v, human=human: v if sid.startswith("t") else dict(
                v, human=human, persona="pass", tags=[] if human == "pass" else ["flat"],
                note="" if human == "pass" else "flat"))
            self.score(rnd)

    def test_gate_ADOPT_when_every_preregistered_requirement_is_met(self):
        p = self.prereg()
        self.arms()
        code, out, _ = self.cli("gate", self.W, "--rule", p)
        self.assertEqual(code, 0, out)
        self.assertIn("prereg sha256: " + sha_file(p), out)
        self.assertIn("decision: ADOPT", out)
        self.assertIn("nothing was deployed", out)

    def test_gate_KEEP_when_the_candidate_does_not_beat_the_baseline(self):
        p = self.prereg()
        self.arms(base_human="pass")
        code, out, _ = self.cli("gate", self.W, "--rule", p)
        self.assertEqual(code, 20, out)
        self.assertIn("decision: KEEP", out)
        self.assertIn("core gain >= 10 pt", out)

    @unittest.skipUnless(shutil.which("git"), "needs git (gate falls back to mtime without it)")
    def test_gate_uses_git_commit_time_and_rejects_edits_after_commit(self):
        p = self.prereg()
        g = lambda *a: subprocess.run(["git", "-C", self.tmp, "-c", "user.name=t", "-c", "user.email=t@t"]
                                      + list(a), stdout=subprocess.DEVNULL, check=True)
        g("init", "-q"); g("add", "prereg.json"); g("commit", "-qm", "prereg")
        time.sleep(1.1)  # commit time has 1 s resolution
        self.arms()
        t = time.time() + 3600
        os.utime(p, (t, t))  # a touch/copy after results must not invalidate a committed prereg
        code, out, _ = self.cli("gate", self.W, "--rule", p)
        self.assertEqual(code, 0, out)
        write_text(p, json.dumps(dict(self.RULE, judge="majority")))  # edited, not committed
        code, out, _ = self.cli("gate", self.W, "--rule", p)
        self.assertEqual(code, 30, out)
        self.assertIn("edited after its last commit", out)

    def test_gate_INVALID_when_prereg_is_written_after_results(self):
        self.arms()
        p = self.prereg(age=3600)
        code, out, _ = self.cli("gate", self.W, "--rule", p)
        self.assertEqual(code, 30, out)
        self.assertIn("prereg after results", out)
        # a typo in the rule is INVALID too, never a silent pass
        p = self.prereg(dict(self.RULE, require={"max_pp": 0.05}))
        code, out, _ = self.cli("gate", self.W, "--rule", p)
        self.assertEqual(code, 30, out)
        self.assertIn("unknown require keys", out)
        # both arms measured on the same persona is not a comparison
        p = self.prereg(dict(self.RULE, baseline=["r1"], candidate=["r3"]))
        code, out, _ = self.cli("gate", self.W, "--rule", p)
        self.assertEqual(code, 30, out)
        self.assertIn("share the same persona hash", out)
