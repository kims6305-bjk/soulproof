import io
import json
import os
from unittest import mock

from soulproof.common import read_text, write_text
from helpers import Base, read_json, read_jsonl, sh_script
from soulproof import generate
from soulproof.common import Refuse, sha_file

ECHO = """import sys
msg = sys.stdin.read()
sysf = sys.argv[1] if len(sys.argv) > 1 else ''
first = open(sysf).read().splitlines()[0] if sysf else ''
print('SYS[%s] IN[%s]' % (first, msg))
"""


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class GenerateTests(Base):
    def test_R4_cmd_backend_stdin_stdout_system_file(self):
        self.init()
        cmd = sh_script(self.tmp, "echo.py", ECHO) + " {system_file}"
        self.gen("r1", backend="cmd", cmd=cmd, holdout=2)
        s = read_jsonl(os.path.join(self.W, "r1", "samples.jsonl"))[0]
        self.assertIn("SYS[# test persona]", s["replies"][0])
        self.assertIn("IN[%s]" % s["turns"][0], s["replies"][0])

    def test_R4_http_backends_request_shape_and_key_never_on_disk(self):
        self.init()
        seen = []

        def fake_urlopen(req, timeout=None):
            seen.append((req.full_url, dict(req.header_items()), json.loads(req.data)))
            if "chat/completions" in req.full_url:
                body = {"choices": [{"message": {"content": "ok"}, "finish_reason": "length"}]}
            else:
                body = {"content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn"}
            return FakeResp(json.dumps(body).encode())

        with mock.patch.dict(os.environ, {"MY_KEY": "sk-SECRET-123"}), \
                mock.patch("urllib.request.urlopen", fake_urlopen):
            self.gen("r1", backend="openai", model="m1", api_key_env="MY_KEY", holdout=1)
            self.gen("r2", backend="anthropic", model="m2", api_key_env="MY_KEY", holdout=1)
        o = [x for x in seen if "chat/completions" in x[0]][0]
        a = [x for x in seen if "/v1/messages" in x[0]][0]
        self.assertEqual(o[1]["Authorization"], "Bearer sk-SECRET-123")
        self.assertEqual(o[2]["messages"][0]["role"], "system")
        self.assertEqual(a[1]["X-api-key"], "sk-SECRET-123")
        self.assertIn("system", a[2])
        self.assertTrue(read_jsonl(os.path.join(self.W, "r1", "samples.jsonl"))[0]["truncated"])
        for root, _, fs in os.walk(self.W):
            for f in fs:
                self.assertNotIn("sk-SECRET-123", open(os.path.join(root, f), encoding="utf-8").read(), f)

    def test_R4_missing_key_refuses_naming_env_var(self):
        self.init()
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(Refuse) as cm:
                self.gen("r1", backend="openai", model="m", api_key_env="NOPE_KEY", holdout=1)
        self.assertIn("NOPE_KEY", str(cm.exception))

    def test_R5_wrap_template_and_ko_turn_labels(self):
        self.init(lang="ko")
        wrap = os.path.join(self.tmp, "wrap.txt")
        write_text(wrap, "[#study] {sender}: @bot {message}")
        cmd = sh_script(self.tmp, "echo.py", ECHO)
        self.gen("r1", backend="cmd", cmd=cmd, wrap=wrap, sender="kim", holdout=60)
        rows = read_jsonl(os.path.join(self.W, "r1", "samples.jsonl"))
        multi = [r for r in rows if len(r["turns"]) > 1][0]
        self.assertIn("[#study] kim: @bot %s" % multi["turns"][0], multi["replies"][0])
        self.assertIn("상대: [#study] kim:", multi["replies"][1])
        self.assertIn("\n나: SYS[", multi["replies"][1])
        self.assertEqual(rows[0]["stamp"]["wrap_sha256"], sha_file(wrap))

    def test_R6_silence_token_stored_and_shown_as_silence(self):
        self.init()
        cmd = sh_script(self.tmp, "quiet.py", "print('NO_REPLY')\n")
        self.gen("r1", backend="cmd", cmd=cmd, silence=["NO_REPLY", "👀"], holdout=3)
        rows = read_jsonl(os.path.join(self.W, "r1", "samples.jsonl"))
        self.assertTrue(all(all(r["silent"]) for r in rows))
        from soulproof import review
        self.assertIn("(silent — reacted only)", review.render_item("abcd1234", ["hi"], ["NO_REPLY"], [True]))

    def test_R7_resume_errors_counted_and_retried(self):
        self.init()
        flag = os.path.join(self.tmp, "fail")
        calls = os.path.join(self.tmp, "calls")
        body = ("import os,sys\nopen(%r,'a').write('x')\nmsg=sys.stdin.read()\n"
                "if os.path.exists(%r) and len(msg) %% 3 == 0: sys.exit(3)\nprint('ok')\n") % (calls, flag)
        cmd = sh_script(self.tmp, "flaky.py", body)
        write_text(flag, "")
        res = self.gen("r1", backend="cmd", cmd=cmd, holdout=20, retries=0)
        self.assertGreater(res["errors"], 0)
        rows = read_jsonl(os.path.join(self.W, "r1", "samples.jsonl"))
        self.assertTrue(all("exit 3" in r["error"] for r in rows if r["error"]))
        os.remove(flag)
        before = len(read_text(calls))
        res2 = self.gen("r1", backend="cmd", cmd=cmd, holdout=20, retries=0)
        self.assertEqual(res2["errors"], 0)
        redone = len(read_text(calls)) - before
        failed_turns = sum(len(r["turns"]) for r in rows if r["error"])
        self.assertLessEqual(redone, failed_turns)  # only failed samples were re-run
        self.assertEqual(res2["samples"], res["samples"])

    def test_R8_stamp_fields(self):
        self.init()
        self.gen("r1", holdout=2)
        s = read_jsonl(os.path.join(self.W, "r1", "samples.jsonl"))[0]
        lock = read_json(os.path.join(self.W, "lock.json"))
        st = s["stamp"]
        for k in ("persona_sha256", "model", "backend", "wrap_sha256", "scenario_sha256", "persona_files"):
            self.assertIn(k, st)
        self.assertEqual(st["scenario_sha256"], lock["scenarios"][s["scenario"]]["sha256"])
        self.assertEqual(st["persona_sha256"], sha_file(os.path.join(self.W, "r1", "persona.md")))

    def test_R25_persona_bundle_dir_and_repeatable_files(self):
        self.init()
        d = os.path.join(self.tmp, "agent")
        os.makedirs(d)
        open(os.path.join(d, "SOUL.md"), "w").write("voice: short and casual\n")
        open(os.path.join(d, "AGENTS.md"), "w").write("rules: never promise reminders\n")
        open(os.path.join(d, "notes.txt"), "w").write("ignored\n")
        extra = os.path.join(self.tmp, "IDENTITY.md")
        write_text(extra, "identity: Haru\n")
        generate.generate(self.W, "r1", generate.Cfg(backend="fake"), holdout=2, log=None,
                          persona=[d, extra])
        system = open(os.path.join(self.W, "r1", "persona.md"), encoding="utf-8").read()
        self.assertLess(system.index("## AGENTS.md"), system.index("## SOUL.md"))
        self.assertLess(system.index("## SOUL.md"), system.index("## IDENTITY.md"))
        self.assertNotIn("ignored", system)
        st = read_jsonl(os.path.join(self.W, "r1", "samples.jsonl"))[0]["stamp"]
        self.assertEqual(st["persona_files"]["SOUL.md"], sha_file(os.path.join(d, "SOUL.md")))
        self.assertEqual(set(st["persona_files"]), {"SOUL.md", "AGENTS.md", "IDENTITY.md"})
        from soulproof import review
        review.split(self.W, "r1", ["claude", "codex"])
        man = read_json(os.path.join(self.W, "r1", "manifest.json"))
        self.assertIn("r1/persona/SOUL.md", man["files"])
        review.review(self.W, "r1", "fake", log=None)
        with open(os.path.join(self.W, "r1", "persona", "SOUL.md"), "a") as f:
            f.write("sneaky edit\n")
        res = self.score("r1")
        self.assertEqual(res["gate"], "INVALID")
        self.assertTrue(any("r1/persona/SOUL.md" in r for r in res["reasons"]), res["reasons"])
