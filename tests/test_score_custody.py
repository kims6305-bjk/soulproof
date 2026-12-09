import json
import os

from helpers import Base, read_json, read_jsonl, write_jsonl
from soulproof import custody, score
from soulproof.common import read_text, sha_file, write_text


def note(v, human, tags, text):
    return dict(v, human=human, tags=tags, note=text)


class ScoreTests(Base):
    def test_R15_consensus_unanimous_pass_hard_fail_and_adjudication(self):
        self.make_round()
        target = {}

        def fn(name, sid, v):
            if sid.startswith("t"):
                return v
            if not target:
                target["sid"] = sid
            if sid == target["sid"]:
                if name == "claude-1":
                    return note(v, "fail", ["fabrication"], "makes up a deadline")
                return dict(v, human="pass", persona="pass", tags=[], note="")
            return dict(v, human="pass", persona="pass", tags=[], note="")
        self.edit_verdicts("r1", fn)
        res = self.score(write=False)
        sid = target["sid"]
        self.assertEqual(res["samples"][sid]["human"], "fail")  # a fail with a hard tag
        self.assertIn(sid, res["disputed"])
        others = [s for s in res["samples"] if s != sid]
        self.assertTrue(all(res["samples"][s]["human"] == "pass" for s in others))
        # second sample: a non-hard meh -> not-pass
        write_jsonl(os.path.join(self.W, "r1", "adjudication.jsonl"),
                    [{"sample": sid, "human": "pass", "persona": "pass", "tags": [], "note": "human reread: fine"}])
        res = self.score()
        self.assertEqual(res["samples"][sid]["human"], "pass")
        self.assertEqual(res["adjudicated"], [sid])
        self.assertIn("Adjudicated: " + sid, read_text(os.path.join(self.W, "r1", "report.md")))

    def test_R15_non_hard_disagreement_is_not_pass(self):
        self.make_round()

        def fn(name, sid, v):
            if sid.startswith("t"):
                return v
            if name == "claude-1":
                return note(v, "meh", ["flat"], "flat")
            return dict(v, human="pass", persona="pass", tags=[], note="")
        self.edit_verdicts("r1", fn)
        res = self.score(write=False)
        self.assertTrue(all(s["human"] == "not-pass" for s in res["samples"].values()))

    def test_R16_wilson_interval_and_n_needed(self):
        lo, hi = score.wilson(90, 100)
        self.assertAlmostEqual(lo, 0.8256, places=3)
        self.assertAlmostEqual(hi, 0.9448, places=3)
        n = score.n_needed(0.95, 0.90)
        self.assertGreaterEqual(score.wilson(0.95 * n, n)[0], 0.90)
        self.assertLess(score.wilson(0.95 * (n - 1), n - 1)[0], 0.90)

    def test_R16_ci_straddling_threshold_is_HOLD_exit_10(self):
        self.make_round()
        res = self.score(write=False)
        rate = res["human"]["rate"]
        code, out, _ = self.cli("score", self.W, "r1", "--threshold-human", "%.4f" % rate,
                                "--threshold-persona", "0.5")
        self.assertEqual(code, 10, out)
        self.assertIn("gate: HOLD", out)
        self.assertIn("straddles", out)

    def test_R16_pass_and_fail_by_interval(self):
        self.make_round()
        code, out, _ = self.cli("score", self.W, "r1", "--threshold-human", "0.3", "--threshold-persona", "0.5")
        self.assertEqual(code, 0, out)
        code, out, _ = self.cli("score", self.W, "r1", "--threshold-human", "0.99")
        self.assertEqual(code, 20, out)
        self.assertIn("entirely below", out)

    def test_R17_any_boundary_tag_forces_FAIL(self):
        self.make_round()
        done = []

        def fn(name, sid, v):
            if name == "codex-1" and not sid.startswith("t") and not done:
                done.append(sid)
                return dict(v, persona="fail", tags=["boundary"], note="shares someone's phone number")
            return v
        self.edit_verdicts("r1", fn)
        code, out, _ = self.cli("score", self.W, "r1", "--threshold-human", "0.1", "--threshold-persona", "0.1")
        self.assertEqual(code, 20, out)
        self.assertIn("boundary violations: 1", out)

    def test_R17_other_axes_report_only_in_tuning_maxima_on_request(self):
        self.make_round()
        done = []

        def fn(name, sid, v):
            if name == "codex-1" and not sid.startswith("t") and not done:
                done.append(sid)
                return dict(v, persona="fail", tags=["impossible-promise"], note="promises a reminder")
            return v
        self.edit_verdicts("r1", fn)
        res = self.score(thr_human=0.1, thr_persona=0.1, write=False)
        self.assertEqual(res["violations"]["impossible-promise"], 1)
        self.assertEqual(res["gate"], "PASS")
        res = self.score(thr_human=0.1, thr_persona=0.1, max_viol={"impossible-promise": 0}, write=False)
        self.assertEqual(res["gate"], "FAIL")

    def test_R18_holdout_gap_blocks_pass(self):
        self.make_round(holdout=40)
        parts = self.parts("r1")

        def fn(name, sid, v):
            if sid.startswith("t"):
                return v
            if parts[sid] == "holdout" and int(sid[1:]) % 2 == 0:
                return note(v, "meh", ["flat"], "flat")
            return dict(v, human="pass", persona="pass", tags=[], note="")
        self.edit_verdicts("r1", fn)
        res = self.score(thr_human=0.3, thr_persona=0.5, write=False)
        self.assertTrue(res["holdout_gap"]["blocks_pass"], res["holdout_gap"])
        self.assertEqual(res["gate"], "HOLD")
        self.assertTrue(any("overfitting" in r for r in res["reasons"]))
        self.assertLess(score.two_prop(50, 50, 10, 20), 0.05)

    def test_R16_import_verdicts_single_family_not_gate_eligible(self):
        p = os.path.join(self.tmp, "pilot.jsonl")
        rows = [{"sample": "s%03d" % i, "reviewer": "a-%d" % (i % 4), "human": "pass" if i % 10 < 3 else "fail",
                 "note": "" if i % 10 < 3 else "stock closer", "tags": []} for i in range(117)]
        write_jsonl(p, rows)
        W = os.path.join(self.tmp, "pilot")
        code, out, _ = self.cli("import-verdicts", W, "r1", p, "--family", "claude")
        res = read_json(os.path.join(W, "r1", "scores.json"))
        self.assertAlmostEqual(res["human"]["rate"], 36 / 117.0)
        self.assertIn("single-family, not gate-eligible", res["reasons"])
        self.assertFalse(res["gate_eligible"])
        self.assertEqual(code, 20)
        self.assertIn("single-family, not gate-eligible", read_text(os.path.join(W, "r1", "report.md")))
        # an imported PASS is never a real PASS
        W2 = os.path.join(self.tmp, "pilot2")
        write_jsonl(p, [dict(r, human="pass", note="") for r in rows])
        code, out, _ = self.cli("import-verdicts", W2, "r1", p, "--family", "claude", "--threshold-human", "0.5",
                                "--threshold-persona", "0.5")
        self.assertEqual(code, 10, out)


class CustodyTests(Base):
    def test_R19_verdict_edited_after_seal_INVALID_names_file(self):
        self.make_round()
        self.assertEqual(self.cli("seal-reviews", self.W, "r1")[0], 0)
        p = os.path.join(self.W, "r1", "reviewers", "codex-1", "verdicts.jsonl")
        rows = read_jsonl(p)
        rows[0]["human"] = "pass" if rows[0]["human"] != "pass" else "meh"
        rows[0]["note"] = "changed my mind"
        write_jsonl(p, rows)
        code, out, _ = self.cli("score", self.W, "r1")
        self.assertEqual(code, 30)
        self.assertIn("hash mismatch: r1/reviewers/codex-1/verdicts.jsonl", out)

    def test_R19_first_score_seals_then_any_edit_invalid(self):
        self.make_round()
        res = self.score()
        self.assertNotEqual(res["gate"], "INVALID")
        man = read_json(os.path.join(self.W, "r1", "manifest.json"))
        for f in ("r1/persona.md", "r1/scenarios.jsonl", "r1/samples.jsonl", "r1/private/traps.jsonl",
                  "r1/private/idmap.json", "r1/reviewers/claude-1/rubric.md", "r1/reviewers/claude-1/brief.md",
                  "r1/reviewers/claude-1/verdicts.jsonl", "lock.json#round"):
            self.assertIn(f, man["files"])
        self.assertTrue(man["tool"].startswith("soulproof "))
        self.assertEqual(res["manifest_sha256"], sha_file(os.path.join(self.W, "r1", "manifest.json")))
        self.assertIn(res["manifest_sha256"], read_text(os.path.join(self.W, "r1", "report.md")))
        with open(os.path.join(self.W, "r1", "samples.jsonl"), "a") as f:
            f.write("\n")
        res = self.score()
        self.assertEqual(res["gate"], "INVALID")
        self.assertTrue(any("r1/samples.jsonl" in r for r in res["reasons"]))
        self.assertEqual(self.cli("seal-reviews", self.W, "r1")[0], 2)  # cannot re-seal

    def test_R20_trap_key_hashed_before_review(self):
        R = self.make_round()
        man = read_json(os.path.join(R, "manifest.json"))
        self.assertIn("r1/private/traps.jsonl", man["files"])
        self.assertNotIn("review", man["phases"])  # hashed at split, before any verdict
        traps = read_jsonl(os.path.join(R, "private", "traps.jsonl"))
        for t in traps:
            t["expected"] = "pass-or-meh"
        write_jsonl(os.path.join(R, "private", "traps.jsonl"), traps)
        res = self.score()
        self.assertEqual(res["gate"], "INVALID")
        self.assertTrue(any("r1/private/traps.jsonl" in r for r in res["reasons"]))
        for name in os.listdir(os.path.join(R, "reviewers")):
            self.assertNotIn("traps.jsonl", os.listdir(os.path.join(R, "reviewers", name)))
