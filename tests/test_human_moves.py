import json
import os

from helpers import Base

from soulproof import human, lint
from soulproof.common import load_lang, read_json, read_text


class Moves(Base):
    def run_lint(self, lang, texts):
        return lint.lint_replies([({"id": "x%d" % i}, t) for i, t in enumerate(texts)], load_lang(lang))

    def test_ko_moves_add_up_across_wordings(self):
        habit = ["무슨 일 있었어요?", "갑자기 왜요?", "왜 그래, 무슨 상황인데", "뭔 일 있어?"]
        res = self.run_lint("ko", habit + ["그거 내일 해도 돼요"] * 6)
        self.assertGreaterEqual(res["moves"]["asks-why"], 0.4)
        self.assertTrue(any("asks-why" in l for l in res["leads"]))

    def test_plain_replies_raise_no_move(self):
        res = self.run_lint("ko", ["점심 뭐 먹었어", "과제는 금요일까지야", "그 파일 다시 올려줘", "응 봤어"] * 3)
        self.assertFalse(any(l.startswith("move") for l in res["leads"]), res["leads"])
        self.assertEqual(max(res["moves"].values()), 0)

    def test_en_and_other_moves(self):
        res = self.run_lint("en", ["that sounds rough. what happened?", "what's wrong?", "ok", "sure"])
        self.assertEqual(res["moves"]["asks-why"], 0.5)
        ko = self.run_lint("ko", ["힘드셨겠다. 편하게 얘기해 줘", "넌 어때?", "먼저 파일 열고 그다음 저장해"])
        self.assertGreater(ko["moves"]["soothe"], 0)
        self.assertGreater(ko["moves"]["bounce-back"], 0)
        self.assertGreater(ko["moves"]["steps"], 0)


class HumanCheck(Base):
    def setUp(self):
        super().setUp()
        self.make_round("r1")
        self.score("r1")
        self.make_round("r2", init=False)
        self.score("r2")

    def test_page_is_blind_and_answers_score(self):
        r = human.make(self.W, "r2", against="r1", pairs=8, singles=6, seed=1)
        self.assertEqual((r["pairs"], r["singles"]), (8, 6))
        page = read_text(r["page"])
        for leak in ('"r1"', '"r2"', "ai_pass", '"new"', "scenario"):
            self.assertNotIn(leak, page)
        key = read_json(os.path.join(self.W, "r2", "human", "key.json"))
        ans = []
        for k in key["questions"]:  # person always picks the new side and always agrees with reviewers
            ans.append({"v": k["new"]} if k["kind"] == "pair" else {"v": "yes" if k["ai_pass"] else "no", "why": ["flat"]})
        f = os.path.join(self.tmp, "a.json")
        with open(f, "w") as fh:
            fh.write("here you go: " + json.dumps({"check_id": key["check_id"], "answers": ans}))
        res = human.score(self.W, "r2", f)
        self.assertEqual(res["pairs"]["new_better"], 8)
        self.assertLess(res["pairs"]["p"], 0.05)
        self.assertEqual(res["verdict"], "person prefers r2")
        self.assertEqual(res["singles"]["agree"], 6)
        self.assertEqual(res["singles"]["disagree"], [])

    def test_wrong_check_id_and_cli(self):
        code, out, _ = self.cli("human", self.W, "r2", "--against", "r1", "--pairs", "4", "--singles", "0")
        self.assertEqual(code, 0, out)
        f = os.path.join(self.tmp, "b.json")
        with open(f, "w") as fh:
            json.dump({"check_id": "nope", "answers": []}, fh)
        code, _, err = self.cli("human", self.W, "r2", "--answers", f)
        self.assertEqual(code, 2)
        self.assertIn("answers are for check", err)

    def test_reply_text_cannot_break_the_page(self):
        q = [{"kind": "single", "turns": ["hi"], "A": ["</script><b>x"]}]
        self.assertNotIn("</script><b>", human._page("id", q, human.UI["ko"]))
