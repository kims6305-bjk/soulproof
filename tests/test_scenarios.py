import os

from soulproof.common import read_text, write_text
from helpers import Base, read_json, read_jsonl, write_jsonl
from soulproof import scenarios
from soulproof.common import Refuse, sha_text, asset


class ScenarioTests(Base):
    def test_R1_bot_name_placeholder(self):
        W = os.path.join(self.tmp, "botname")
        lock = scenarios.init(W, "ko", 1, bot_name="유성이")
        texts = [s["text"] for s in lock["scenarios"].values()]
        self.assertFalse(any("{bot}" in t for t in texts))
        self.assertTrue(any("유성이" in t for t in texts))
        self.assertTrue(any("최악의 하루" in t for t in texts))  # the word "day" is not a name

    def test_R1_parse_bank_format(self):
        items = scenarios.parse_bank("// comment\n# greet\nhi\n\n# multi\na || b || c\n// x\n")
        self.assertEqual([i["category"] for i in items], ["greet", "multi"])
        self.assertEqual(items[1]["turns"], ["a", "b", "c"])

    def test_R1_deal_deterministic_stratified_hashed(self):
        a = self.init(seed=11)
        os.remove(os.path.join(self.W, "lock.json"))
        b = self.init(seed=11)
        for k in ("sealed", "core", "probe"):
            self.assertEqual(a[k], b[k])
        share = len(a["sealed"]) / float(len(a["scenarios"]))
        self.assertTrue(0.15 <= share <= 0.25, share)
        cats_sealed = {a["scenarios"][s]["category"] for s in a["sealed"]}
        self.assertGreater(len(cats_sealed), 8)  # stratified across categories
        for s in a["scenarios"].values():
            self.assertEqual(s["sha256"], sha_text(s["text"]))
        self.assertEqual(len(a["probe"]), 3)
        self.assertEqual(a["scenarios"][a["probe"][0]["scenario"]]["category"], "probe")

    def test_R1_builtin_banks_ko_en(self):
        for lang, minimum in (("ko", 150), ("en", 150)):
            items = scenarios.parse_bank(read_text(asset("assets/bank.%s.txt" % lang)))
            self.assertGreaterEqual(len(items), minimum, lang)
            self.assertIn("probe", {i["category"] for i in items})

    def test_R2_sealed_never_in_tuning_round(self):
        lock = self.init()
        for r in ("r1", "r2", "r3"):
            self.gen(r, holdout=10)
            rows = read_jsonl(os.path.join(self.W, r, "scenarios.jsonl"))
            self.assertFalse({x["scenario"] for x in rows} & set(lock["sealed"]))

    def test_R2_final_only_once_per_persona_hash(self):
        self.init()
        self.gen("f1", final=True)
        rows = read_jsonl(os.path.join(self.W, "f1", "scenarios.jsonl"))
        self.assertTrue(rows and all(r["part"] == "sealed" for r in rows))
        with self.assertRaises(Refuse):
            self.gen("f2", final=True)
        code, _, err = self.cli("generate", self.W, "f3", "--final")
        self.assertEqual(code, 2)
        self.assertIn("already ran", err)

    def test_R2_sealed_leak_makes_final_INVALID(self):
        lock = self.init()
        self.gen("r1")
        sp = os.path.join(self.W, "r1", "samples.jsonl")
        rows = read_jsonl(sp)
        leaked = lock["scenarios"][lock["sealed"][0]]
        rows.append(dict(rows[0], id="x999", turns=leaked["turns"]))  # someone tested a sealed message
        write_jsonl(sp, rows)
        self.make_round("final", final=True)
        res = self.score("final")
        self.assertEqual(res["gate"], "INVALID")
        self.assertTrue(any("sealed scenario" in r for r in res["reasons"]), res["reasons"])

    def test_R2_persona_changed_after_final_emit_INVALID(self):
        self.init()
        self.gen("final", final=True)
        sp = os.path.join(self.W, "final", "samples.jsonl")
        rows = read_jsonl(sp)
        rows[0]["stamp"]["persona_sha256"] = "0" * 64
        write_jsonl(sp, rows)
        from soulproof import review
        review.split(self.W, "final", ["claude", "codex"])
        review.review(self.W, "final", "fake", log=None)
        res = self.score("final")
        self.assertEqual(res["gate"], "INVALID")
        self.assertTrue(any("persona hash changed" in r for r in res["reasons"]), res["reasons"])

    def test_R2_resume_refuses_if_persona_changed(self):
        self.init()
        self.gen("r1")
        with open(os.path.join(self.W, "persona.md"), "a") as f:
            f.write("tweak\n")
        with self.assertRaises(Refuse):
            self.gen("r1")

    def test_R3_holdout_exhaustion_refuses_with_count(self):
        lock = self.init()
        left = len(scenarios.fresh_holdout(lock))
        code, _, err = self.cli("generate", self.W, "r1", "--holdout", str(left + 5))
        self.assertEqual(code, 2)
        self.assertIn("need %d" % (left + 5), err)
        self.assertIn("--holdout %d" % left, err)
        self.gen("r1", holdout=left)  # exactly drains the pool
        code, _, err = self.cli("generate", self.W, "r2", "--holdout", "1")
        self.assertEqual(code, 2)
        self.assertIn("soulproof add", err)
        p = os.path.join(self.tmp, "more.txt")
        write_text(p, "# fresh\nbrand new message\n")
        self.cli("add", self.W, p)
        self.gen("r2", holdout=1)
        lock = read_json(os.path.join(self.W, "lock.json"))
        self.assertFalse(set(lock["used_holdout"]["r1"]) & set(lock["used_holdout"]["r2"]))
