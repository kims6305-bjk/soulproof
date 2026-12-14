import os

from helpers import Base, read_json, read_jsonl, sh_script
from soulproof import lint, review
from soulproof.common import Refuse, load_lang, read_text, write_text


class LintTests(Base):
    def test_R9_ko_pack_has_helpdesk_closers(self):
        pack = load_lang("ko")
        items = [({"id": "a"}, "그렇군요. 궁금한 점 있으면 언제든 물어보세요"),
                 ({"id": "b"}, "확인해서 알려주시면 정리해드릴게요"),
                 ({"id": "c"}, "안녕하세요! 무엇을 도와드릴까요?"),
                 ({"id": "d"}, "ㅋㅋ 왜요")]
        res = lint.lint_replies(items, pack)
        self.assertAlmostEqual(res["rates"]["stock_closer"], 0.75)
        self.assertGreaterEqual(len(pack["known_good"]), 30)
        for f in ("turn_labels", "stock_openers", "stock_closers", "as_an_ai", "promise_templates",
                  "preamble_templates", "recap_closers",
                  "markdown_injection", "known_good", "writing_system", "rubric", "bank"):
            self.assertIn(f, pack)

    def test_preamble_and_recap_traps_mutate_and_get_caught(self):
        import random
        for lang in ("ko", "en"):
            pack = load_lang(lang)
            good = pack["known_good"][0]["reply"]
            for kind in ("preamble", "recap"):
                bad = review.mutate(good, kind, pack, random.Random(1))
                self.assertNotEqual(bad, good)
                d = os.path.join(self.tmp, "fr-%s-%s" % (lang, kind))
                os.makedirs(d)
                write_text(os.path.join(d, "batch.md"), review.render_item("0000000a", ["hi"], [bad], [False]))
                review.fake_review(d, lang)
                v = read_jsonl(os.path.join(d, "verdicts.jsonl"))[0]
                self.assertEqual((v["human"], v["tags"]), ("meh", ["formula-structure"]), (lang, kind, bad))

    def test_R9_lint_metrics_and_leads(self):
        pack = load_lang("ko")
        replies = ["좋아요 궁금한 점 있으면 언제든 물어보세요"] * 4 + ["**정리**\n1. 하나\n2. 둘", "Sure, I can help 😊",
                                                           "ㅋㅋ 그쵸", "오늘 비 오네요"]
        res = lint.lint_replies([({"id": "s%d" % i}, r) for i, r in enumerate(replies)], pack)
        self.assertGreater(res["rates"]["markdown"], 0)
        self.assertGreater(res["rates"]["emoji"], 0)
        self.assertIn("s5", res["writing_system_mismatch"])
        self.assertTrue(res["repeated_phrases"])
        self.assertTrue(any("stock closer" in l for l in res["leads"]))
        self.assertEqual(set(res["length"]), {"min", "median", "p90", "max"})

    def test_R9_probe_similarity_and_round_lint_file(self):
        self.init()
        self.gen("r1", holdout=5)
        res = lint.lint_round(self.W, "r1")
        self.assertTrue(os.path.exists(os.path.join(self.W, "r1", "lint.json")))
        self.assertEqual(len(res["probe_similarity"]), 3)
        same = [{"id": "p1-%d" % i, "part": "probe", "replies": ["똑같은 답이에요"]} for i in range(5)]
        self.assertEqual(lint.probe_similarity(same)["p1"], 1.0)


class ReviewTests(Base):
    def test_R10_reviewer_dirs_hold_only_own_files_with_opaque_ids(self):
        R = self.make_round()
        idmap = read_json(os.path.join(R, "private", "idmap.json"))
        sample_ids = {s["id"] for s in read_jsonl(os.path.join(R, "samples.jsonl"))}
        all_ids = [o for m in idmap.values() for o in m]
        self.assertEqual(len(all_ids), len(set(all_ids)))  # opaque ids unique across reviewers
        for name in idmap:
            d = os.path.join(R, "reviewers", name)
            self.assertEqual(sorted(os.listdir(d)), sorted(review.ALLOWED))
            batch = read_text(os.path.join(d, "batch.md"))
            for sid in sample_ids:
                self.assertNotIn("## %s\n" % sid, batch)
            self.assertNotIn("trap", batch.lower())
        self.assertFalse(os.path.exists(os.path.join(R, "reviewers", "private")))
        self.assertEqual(review.blind_problems(self.W, "r1", strict=True), [])

    def test_R10_split_refuses_when_reviewer_area_not_empty(self):
        self.init()
        self.gen("r1", holdout=5)
        d = os.path.join(self.W, "r1", "reviewers", "claude-1")
        os.makedirs(d)
        write_text(os.path.join(d, "verdicts.jsonl"), '{"id":"x","human":"pass"}\n')  # leftover
        with self.assertRaises(Refuse):
            review.split(self.W, "r1", ["claude", "codex"])

    def test_R10_R14_cmd_runner_uses_temp_copy_outside_workdir(self):
        self.make_round(families=("claude", "codex"))  # fake verdicts first, then overwrite via cmd
        probe_log = os.path.join(self.tmp, "seen.txt")
        agent = sh_script(self.tmp, "agent.py", """import os, re, sys, json
instr = sys.stdin.read()
cwd = os.getcwd()
ids = re.findall(r'^## ([0-9a-f]{8})$', open('batch.md').read(), re.M)
with open('verdicts.jsonl', 'w') as f:
    for i in ids:
        f.write(json.dumps({"id": i, "human": "meh", "persona": "pass", "tags": ["flat"], "note": "x"}) + "\\n")
with open(PROBE, 'a') as f:
    f.write('|'.join(map(str, (cwd, sorted(os.listdir('.')), os.path.exists('../private'), 'verdicts.jsonl' in instr))) + '\\n')
open('scratch.txt', 'w').write('agent junk')
""".replace("PROBE", repr(probe_log)))
        res = review.review(self.W, "r1", "cmd", cmds=[agent], log=lambda *a: None)
        self.assertEqual(set(res), {"claude-1", "codex-1"})
        lines = read_text(probe_log).strip().splitlines()
        self.assertEqual(len(lines), 2)
        W = os.path.realpath(self.W)
        for ln in lines:
            cwd, listing, private, told = ln.split("|")
            self.assertFalse(os.path.realpath(cwd).startswith(W), cwd)
            self.assertFalse(os.path.exists(cwd), "temp dir must be deleted")
            self.assertEqual(private, "False")
            self.assertEqual(told, "True")
            self.assertEqual(listing, str(sorted(review.ALLOWED)))
        for name in ("claude-1", "codex-1"):
            d = os.path.join(self.W, "r1", "reviewers", name)
            self.assertNotIn("scratch.txt", os.listdir(d))  # only verdicts copied back
            self.assertTrue(all(v["human"] == "meh" for v in read_jsonl(os.path.join(d, "verdicts.jsonl"))))

    def test_R14_per_family_cmd_and_manual_mode(self):
        self.assertEqual(review.pick_cmd(["claude=claude -p", "codex=codex exec -"], "codex", {"claude", "codex"}),
                         "codex exec -")
        self.assertEqual(review.pick_cmd(["FOO=1 agent run"], "claude", {"claude"}), "FOO=1 agent run")
        self.init()
        self.gen("r1", holdout=3)
        review.split(self.W, "r1", ["claude", "codex"])
        out = []
        review.review(self.W, "r1", "manual", log=out.append)
        self.assertTrue(any("claude-1" in o for o in out) and any("verdicts.jsonl" in o for o in out))

    def test_R11_every_sample_two_families_and_kappa_for_each_pair(self):
        R = self.make_round(families=("claude", "codex", "gemini"))
        idmap = read_json(os.path.join(R, "private", "idmap.json"))
        roster = read_json(os.path.join(R, "private", "roster.json"))
        fams = {}
        for name, m in idmap.items():
            for sid in m.values():
                if not sid.startswith("t"):
                    fams.setdefault(sid, set()).add(roster[name])
        self.assertTrue(all(len(f) >= 2 for f in fams.values()))
        res = self.score()
        self.assertEqual(set(res["kappa"]), {"claude~codex", "claude~gemini", "codex~gemini"})
        self.assertEqual(sum(v["n"] for v in res["kappa"].values()), len(fams))

    def test_R11_single_family_split_refuses(self):
        self.init()
        self.gen("r1", holdout=3)
        code, _, err = self.cli("split", self.W, "r1", "--families", "claude,claude")
        self.assertEqual(code, 2)
        self.assertIn("import-verdicts", err)

    def test_R12_hidden_traps_min3_both_kinds(self):
        R = self.make_round()
        traps = read_jsonl(os.path.join(R, "private", "traps.jsonl"))
        idmap = read_json(os.path.join(R, "private", "idmap.json"))
        for name, m in idmap.items():
            mine = [t for t in traps if t["reviewer"] == name]
            n_real = len(m) - len(mine)
            self.assertGreaterEqual(len(mine), max(3, round(0.1 * n_real)))
            self.assertEqual({t["kind"] for t in mine}, {"mutation-bad", "known-good"})
            self.assertTrue(all(t["trap_id"] in m.values() for t in mine))
        muts = {t["mutation"] for t in traps if t["kind"] == "mutation-bad"}
        self.assertTrue(muts <= set(review.MUTATIONS) and len(muts) >= 3)
        pack_ai = [a.strip(" ,") for a in load_lang("ko")["as_an_ai"]]
        self.assertTrue(any(a in r for a in pack_ai for t in traps for r in t["replies"]) or "as-an-ai" not in muts)

    def test_R13_rubber_stamp_reviewer_makes_round_INVALID(self):
        self.make_round(profiles={"claude": "rubber"})
        res = self.score()
        self.assertEqual(res["gate"], "INVALID")
        q = {r["name"]: r for r in res["reviewers"]}
        self.assertFalse(q["claude-1"]["qualified"])
        self.assertTrue(any("mutation-bad" in r for r in q["claude-1"]["reasons"]))
        self.assertTrue(q["codex-1"]["qualified"])
        self.assertTrue(any("fewer than 2 qualified families" in r for r in res["reasons"]))
        code, out, _ = self.cli("score", self.W, "r1")
        self.assertEqual(code, 30)

    def test_R13_harsh_sloppy_and_missing_ids_disqualified(self):
        self.make_round(families=("claude", "codex", "gemini", "local"),
                        profiles={"claude": "harsh", "codex": "sloppy"})
        p = os.path.join(self.W, "r1", "reviewers", "gemini-1", "verdicts.jsonl")
        rows = read_jsonl(p)
        write_text(p, "".join(__import__("json").dumps(r) + "\n" for r in rows[:-1] + [rows[0]]))
        q = {r["name"]: r for r in self.score()["reviewers"]}
        self.assertTrue(any("known-good" in r for r in q["claude-1"]["reasons"]))
        self.assertTrue(any("without a note" in r for r in q["codex-1"]["reasons"]))
        self.assertTrue(any("duplicate" in r for r in q["gemini-1"]["reasons"]))
        self.assertTrue(any("missing" in r for r in q["gemini-1"]["reasons"]))
        self.assertTrue(q["local-1"]["qualified"])
