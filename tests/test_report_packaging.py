import ast
import os
import shutil
import sys
import sysconfig
import time

from helpers import ROOT, Base, read_json, write_jsonl
from soulproof import report, score
from soulproof.common import EXIT, asset, load_lang, read_text, sha_file


class ReportTests(Base):
    def test_R21_report_and_scores_sections(self):
        self.make_round()
        res = self.score()
        s = read_json(os.path.join(self.W, "r1", "scores.json"))
        for k in ("gate", "reasons", "human", "persona", "violations", "kappa", "reviewers", "holdout_gap",
                  "manifest_sha256", "top_tags", "worst", "disputed", "lint_leads", "fix_routing"):
            self.assertIn(k, s)
        md = read_text(os.path.join(self.W, "r1", "report.md"))
        for h in ("# Gate:", "Wilson 95% CI", "Hard violations", "Cohen's κ", "Reviewer qualification",
                  "Holdout gap", "Top tags", "Lint leads", "Worst examples", "Disputed samples", res["manifest_sha256"]):
            self.assertIn(h, md)

    def test_R22_compare_paired_core(self):
        self.make_round("r1")
        self.make_round("r2")
        self.score("r1")
        self.score("r2")
        res = report.compare(self.W, "r1", "r2")
        self.assertGreater(res["shared"], 30)
        self.assertTrue(0 <= res["p"] <= 1)
        code, out, _ = self.cli("compare", self.W, "r1", "r2")
        self.assertEqual(code, 0)
        self.assertIn("McNemar", out)
        self.assertAlmostEqual(score.mcnemar(0, 10), 2 / 1024.0)
        self.assertEqual(score.mcnemar(3, 3), 1.0)

    def test_R22b_compare_by_family_majority_and_pooled_draws(self):
        from soulproof.common import write_json
        # 12 core scenarios. Arm A: everyone fails. Arm B: claude+codex pass, gemini fails all.
        def put(r, votes_for):
            os.makedirs(os.path.join(self.W, r), exist_ok=True)
            smp = {}
            for i in range(12):
                v = votes_for(i)
                smp["c%02d" % i] = {"scenario": "s%02d" % i, "part": "core",
                                    "human": "pass" if all(x == "pass" for x in v.values()) else "not-pass",
                                    "persona": "pass", "votes": {n: x + "/pass" for n, x in v.items()}}
            write_json(os.path.join(self.W, r, "scores.json"), {"samples": smp})
        fail = lambda i: {"claude-1": "meh", "codex-1": "meh", "gemini-1": "meh"}
        two = lambda i: {"claude-1": "pass", "codex-1": "pass", "gemini-1": "meh"}
        put("a", fail); put("b", two); put("a2", fail); put("b2", fail)
        r = report.compare(self.W, "a", "b", by_family=True)
        self.assertEqual(r["improved"], [])                       # unanimous rule sees nothing
        self.assertLess(r["families"]["claude"]["p"], 0.05)       # each family sees +12/-0
        self.assertEqual(r["families"]["gemini"]["p"], 1.0)
        self.assertEqual(len(report.compare(self.W, "a", "b", judge="majority")["improved"]), 12)
        pooled = report.compare(self.W, "a,a2", "b,b2", judge="majority")   # b2 cancels half of b
        self.assertEqual((pooled["rate_a"], pooled["rate_b"], len(pooled["improved"])), (0.0, 0.5, 12))
        code, out, _ = self.cli("compare", self.W, "a", "b", "--by-family")
        self.assertEqual(code, 0)
        self.assertIn("claude", out)
        put("c", lambda i: {"claude-1": "pass", "gemini-1": "meh"})   # codex disqualified in this round
        code, out, _ = self.cli("compare", self.W, "a", "c", "--by-family")
        self.assertEqual(code, 0)
        self.assertIn("codex    no qualified votes", out)

    def test_R26_fix_routing_voice_vs_rules_quotes_lines_never_edits(self):
        self.init()
        d = os.path.join(self.tmp, "agent")
        shutil.copytree(asset("assets/demo/persona"), d)
        before = {f: sha_file(os.path.join(d, f)) for f in os.listdir(d)}
        from soulproof import generate, review
        generate.generate(self.W, "r1", generate.Cfg(backend="fake"), holdout=20, log=None, persona=[d])
        review.split(self.W, "r1", ["claude", "codex"])
        review.review(self.W, "r1", "fake", log=None)
        done = []

        def fn(name, sid, v):
            if name == "codex-1" and not sid.startswith("t") and not done:
                done.append(sid)
                return dict(v, human="meh", persona="fail", tags=["impossible-promise"], note="내일 알림 약속")
            return v
        self.edit_verdicts("r1", fn)
        res = self.score()
        fr = res["fix_routing"]
        self.assertEqual(fr["voice"]["file"], "SOUL.md")
        self.assertEqual(fr["rules"]["file"], "AGENTS.md")
        vtags = {f["tag"] for f in fr["voice"]["findings"]}
        rtags = {f["tag"] for f in fr["rules"]["findings"]}
        self.assertIn("assistant-voice", vtags)
        self.assertEqual(rtags, {"impossible-promise"})
        promise = fr["rules"]["findings"][0]["lines"]
        self.assertTrue(promise and "약속" in promise[0]["text"], promise)
        closer = [f for f in fr["voice"]["findings"] if f["tag"] == "assistant-voice"][0]["lines"]
        self.assertTrue(any("궁금한 점" in l["text"] for l in closer), closer)
        md = read_text(os.path.join(self.W, "r1", "report.md"))
        self.assertIn("voice file: `SOUL.md`", md)
        self.assertIn("rules file: `AGENTS.md`", md)
        self.assertEqual(before, {f: sha_file(os.path.join(d, f)) for f in os.listdir(d)})
        res = self.score(voice_file="STYLE.md")
        self.assertFalse(res["fix_routing"]["voice"]["found"])


class PackagingTests(Base):
    def test_R23_stdlib_only(self):
        stdlib = sysconfig.get_paths()["stdlib"]
        pkg = os.path.join(ROOT, "soulproof")
        mods = set()
        for f in os.listdir(pkg):
            if f.endswith(".py"):
                for node in ast.walk(ast.parse(read_text(os.path.join(pkg, f)))):
                    if isinstance(node, ast.Import):
                        mods |= {a.name.split(".")[0] for a in node.names}
                    elif isinstance(node, ast.ImportFrom) and node.level == 0:
                        mods.add(node.module.split(".")[0])
        import importlib.util
        for m in mods:
            spec = importlib.util.find_spec(m)
            origin = getattr(spec, "origin", None) or ""
            self.assertTrue(m in sys.builtin_module_names or origin in ("built-in", "frozen")
                            or origin.startswith(stdlib), "%s from %s" % (m, origin))

    def test_R23_entry_points_and_exit_codes(self):
        pp = read_text(os.path.join(ROOT, "pyproject.toml"))
        self.assertIn('soulproof = "soulproof.cli:main"', pp)
        self.assertIn('sproof = "soulproof.cli:main"', pp)
        self.assertIn("dependencies = []", pp)
        self.assertEqual(EXIT, {"PASS": 0, "HOLD": 10, "FAIL": 20, "INVALID": 30})
        code, _, err = self.cli("score", os.path.join(self.tmp, "nowhere"), "r1")
        self.assertEqual(code, 2)
        self.assertIn("soulproof init", err)

    def test_R24_demo_offline_under_60s_and_assets(self):
        t0 = time.time()
        out = os.path.join(self.tmp, "demo")
        code, stdout, _ = self.cli("demo", "--out", out)
        self.assertEqual(code, 0)
        self.assertLess(time.time() - t0, 60)
        self.assertIn("gate: ", stdout)
        self.assertTrue(os.path.exists(os.path.join(out, "r1", "report.md")))
        s = read_json(os.path.join(out, "r1", "scores.json"))
        self.assertTrue(s["kappa"] and all(r["qualified"] for r in s["reviewers"]))
        skill = read_text(os.path.join(ROOT, "SKILL.md"))
        for cmd in ("init", "generate", "lint", "split", "review", "score", "compare", "import-verdicts", "demo"):
            self.assertIn("soulproof " + cmd, skill)
        for lang in ("ko", "en"):
            self.assertGreaterEqual(len(load_lang(lang)["known_good"]), 30)
            self.assertTrue(os.path.exists(asset(load_lang(lang)["rubric"])))
        rub = read_text(asset("assets/rubric.ko.md"))
        self.assertIn("8분의 1", rub)
        self.assertIn("침묵", rub)
