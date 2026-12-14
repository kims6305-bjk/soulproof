"""Command line. Exit codes: 0 PASS, 10 HOLD, 20 FAIL, 30 INVALID, 2 usage/refusal.
`gate`: 0 ADOPT, 20 KEEP, 30 INVALID. `patch`: 0 candidate written, 10 patcher changed nothing."""
import argparse
import json
import os
import shutil
import sys
import tempfile
import time

from .common import EXIT, NAME, TAGLINE, USAGE, VERSION, Refuse, asset
from . import custody, generate, human, lint, patch, report, review, scenarios, score


def _viol(s):
    out = {}
    for part in (s or "").split(","):
        if part.strip():
            k, v = part.split("=")
            out[k.strip()] = int(v)
    return out or None


def _print_score(res, W, rnd):
    print("gate: %s" % res["gate"])
    for r in res["reasons"]:
        print("  - " + r)
    h = res["human"]
    if h["n"]:
        print("human: %.1f%% CI [%.1f, %.1f] n=%d" % (100 * h["rate"], 100 * h["ci"][0], 100 * h["ci"][1], h["n"]))
    print("report: %s" % os.path.join(W, rnd, "report.md"))
    print("manifest sha256: %s" % res["manifest_sha256"])


def cmd_init(a):
    lock = scenarios.init(a.W, a.lang, a.seed, a.bank, not a.no_builtin, bot_name=a.bot_name, sealed_frac=a.sealed,
                          core_frac=a.core, probe_k=a.probe, probe_times=a.probe_times)
    print("dealt %d scenarios: sealed %d, core %d, probe %d, holdout pool %d -> %s"
          % (len(lock["scenarios"]), len(lock["sealed"]), len(lock["core"]), len(lock["probe"]),
             len(scenarios.holdout_pool(lock)), os.path.join(a.W, "lock.json")))


def cmd_add(a):
    print("added %d fresh holdout scenarios" % len(scenarios.add(a.W, a.file)))


def cmd_generate(a):
    cfg = generate.Cfg(backend=a.backend, model=a.model, cmd=a.cmd, base_url=a.base_url,
                       api_key_env=a.api_key_env, max_tokens=a.max_tokens, timeout=a.timeout,
                       wrap=a.wrap, sender=a.sender, silence=a.silence, retries=a.retries)
    res = generate.generate(a.W, a.round, cfg, holdout=a.holdout, final=a.final, persona=a.persona)
    print(json.dumps(res))


def cmd_lint(a):
    res = lint.lint_round(a.W, a.round)
    print("lint: %d replies, median length %d" % (res["n"], res["length"]["median"]))
    for l in res["leads"]:
        print("  - " + l)


def cmd_split(a):
    res = review.split(a.W, a.round, a.families.split(","), a.per_family, a.coverage, a.trap_frac, a.trap_min)
    print(json.dumps(res))
    print("reviewer dirs: %s (give each one ONLY its own dir)" % review.rdir(a.W, a.round))


def cmd_review(a):
    prof = dict(p.split("=") for p in a.fake_profile) if a.fake_profile else None
    print(json.dumps(review.review(a.W, a.round, a.runner, a.cmd, a.timeout, prof)))


def cmd_seal(a):
    m = custody.seal(a.W, a.round)
    print("sealed %d files; review phase %s" % (len(m["files"]), m["phases"]["review"]))


def cmd_score(a):
    res = score.score(a.W, a.round, a.threshold_human, a.threshold_persona, _viol(a.max_violations),
                      a.voice_file, a.rules_file)
    _print_score(res, a.W, a.round)
    return EXIT[res["gate"]]


def cmd_import(a):
    n = score.import_verdicts(a.W, a.round, a.file, a.family, a.lang)
    print("imported %d verdict rows" % n)
    return cmd_score(a)


def cmd_compare(a):
    res = report.compare(a.W, a.ra, a.rb, a.judge, a.by_family)
    if not res["shared"]:
        print("no shared core scenarios")
        return 0
    print("judge: %s" % a.judge)
    print("core scenarios shared: %d  %s %.1f%% -> %s %.1f%%"
          % (res["shared"], a.ra, 100 * res["rate_a"], a.rb, 100 * res["rate_b"]))
    print("improved (%d): %s" % (len(res["improved"]), ",".join(res["improved"]) or "-"))
    print("regressed (%d): %s" % (len(res["regressed"]), ",".join(res["regressed"]) or "-"))
    print("McNemar exact p=%.3f -> %s" % (res["p"], "exceeds noise" if res["exceeds_noise"] else "within noise"))
    for f, r in sorted(res.get("families", {}).items()):
        if not r["shared"]:
            print("  %-8s no qualified votes in one arm (reviewer disqualified?) -> not tested" % f)
            continue
        print("  %-8s %.1f%% -> %.1f%%  +%d/-%d  p=%.3f %s" % (
            f, 100 * r["rate_a"], 100 * r["rate_b"], len(r["improved"]), len(r["regressed"]), r["p"],
            "exceeds noise" if r["exceeds_noise"] else "within noise"))
    return 0


def cmd_human(a):
    if a.answers:
        r = human.score(a.W, a.round, a.answers)
        p, s = r["pairs"], r["singles"]
        if p["new_better"] + p["old_better"] + p["same"]:
            print("pairs: %s better %d, %s better %d, same %d, p=%.3f -> %s" % (
                a.round, p["new_better"], r["against"], p["old_better"], p["same"], p["p"], r["verdict"]))
        if s["n"]:
            print("singles: person agrees with reviewers on %d/%d, kappa=%s" % (
                s["agree"], s["n"], "n/a" if s["kappa"] is None else "%.2f" % s["kappa"]))
            for d in s["disagree"]:
                print("  %s reviewers %s, person %s %s" % (d["sample"], d["ai"], d["person"], ",".join(d["why"])))
        if r["reasons"]:
            print("person's reasons: " + ", ".join("%s x%d" % kv for kv in r["reasons"]))
        print("if the person disagrees with the gate, the person wins: put the reason into brief.md")
        return 0
    r = human.make(a.W, a.round, a.against, a.pairs, a.singles, a.seed)
    print("page: %s (%d pairs, %d singles, check %s)" % (r["page"], r["pairs"], r["singles"], r["check_id"]))
    print("send the page to a person; do not say which round is new. then: soulproof human %s %s --answers FILE"
          % (a.W, a.round))
    return 0


def cmd_patch(a):
    res = patch.patch(a.W, a.round, a.persona, a.out, a.cmd, a.timeout, a.patcher_family, a.history)
    for w in res["warnings"]:
        sys.stderr.write("warning: %s\n" % w)
    notes = os.path.normpath(a.out) + ".notes"
    if not res["changed"]:
        print("patcher changed no persona file; no candidate written. notes: %s %s" % (notes, res["notes"]))
        return patch.NO_CHANGE
    print("candidate: %s (changed: %s)" % (res["candidate"], ", ".join(res["changed"])))
    print("diff: %s.diff  notes: %s %s" % (res["candidate"], notes, res["notes"]))
    print("original untouched: %s" % res["source"])
    print("candidate bundle sha256: %s" % res["candidate_bundle_sha256"])
    return 0


def cmd_gate(a):
    res = patch.gate(a.W, a.rule)
    print("prereg sha256: %s" % res["prereg_sha256"])
    if res.get("prereg_time"):
        print("prereg time: %s" % res["prereg_time"])
    for ok, text in res["checks"]:
        print("  %s %s" % ("ok  " if ok else "MISS", text))
    print("decision: %s" % res["decision"])
    for r in res["reasons"]:
        print("  - " + r)
    if res["decision"] == "ADOPT":
        print("nothing was deployed; deploying the candidate is a human decision")
    return patch.GATE_EXIT[res["decision"]]


def cmd_demo(a):
    t0 = time.time()
    W = a.out or tempfile.mkdtemp(prefix="soulproof-demo-")
    if os.path.exists(os.path.join(W, "lock.json")):
        raise Refuse("%s already has a demo; pass a new --out" % W)
    os.makedirs(W, exist_ok=True)
    shutil.copy(asset("assets/demo/brief.md"), os.path.join(W, "brief.md"))
    persona = os.path.join(W, "persona")
    shutil.copytree(asset("assets/demo/persona"), persona)
    lock = scenarios.init(W, "ko", 7)
    print("1. init: %d scenarios dealt (seed 7)" % len(lock["scenarios"]))
    res = generate.generate(W, "r1", generate.Cfg(backend="fake", silence=["NO_REPLY"]), holdout=20,
                            persona=[persona], log=None)
    print("2. generate (fake backend, persona bundle SOUL.md + AGENTS.md): %s" % json.dumps(res))
    lr = lint.lint_round(W, "r1")
    print("3. lint leads: %s" % ("; ".join(lr["leads"][:3]) or "none"))
    sp = review.split(W, "r1", ["claude", "codex"])
    print("4. split: %s + %d hidden traps" % (sp["reviewers"], sp["traps"]))
    review.review(W, "r1", "fake", log=None)
    print("5. review: fake careful reviewers wrote verdicts.jsonl in their own dirs")
    res = score.score(W, "r1")
    print("6. score:")
    _print_score(res, W, "r1")
    print("demo finished in %.1fs (work dir %s)" % (time.time() - t0, W))
    return 0


def parser():
    p = argparse.ArgumentParser(prog=NAME, description="%s %s — %s" % (NAME, VERSION, TAGLINE))
    p.add_argument("--version", action="version", version="%s %s" % (NAME, VERSION))
    sub = p.add_subparsers(dest="command")
    sub.required = True

    def add(name, fn, help_):
        s = sub.add_parser(name, help=help_)
        s.set_defaults(fn=fn)
        return s

    s = add("init", cmd_init, "deal scenarios into lock.json (once)")
    s.add_argument("W")
    s.add_argument("--lang", default="ko")
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--bank", action="append", default=[], help="extra scenario file (repeatable)")
    s.add_argument("--no-builtin", action="store_true")
    s.add_argument("--bot-name", help="replaces {bot} in scenario banks (default from language pack)")
    s.add_argument("--sealed", type=float, default=0.2)
    s.add_argument("--core", type=float, default=0.35)
    s.add_argument("--probe", type=int, default=3)
    s.add_argument("--probe-times", type=int, default=5)

    s = add("add", cmd_add, "add fresh holdout scenarios from a bank file")
    s.add_argument("W")
    s.add_argument("file")

    s = add("generate", cmd_generate, "emit a round's scenarios and generate replies (resumable)")
    s.add_argument("W")
    s.add_argument("round")
    s.add_argument("--persona", action="append", help="persona FILE or DIR, repeatable (default W/persona.md)")
    s.add_argument("--backend", default="fake", choices=sorted(generate.BACKENDS))
    s.add_argument("--model")
    s.add_argument("--cmd", help="cmd backend: shell command; message on stdin; {system_file} = persona path")
    s.add_argument("--base-url")
    s.add_argument("--api-key-env", help="NAME of the env var holding the key")
    s.add_argument("--max-tokens", type=int, default=400)
    s.add_argument("--timeout", type=int, default=120)
    s.add_argument("--retries", type=int, default=1)
    s.add_argument("--wrap", help="template file with {message} and optional {sender}")
    s.add_argument("--sender", default="member")
    s.add_argument("--silence", action="append", default=[], help="silence token, repeatable")
    s.add_argument("--holdout", type=int, default=20)
    s.add_argument("--final", action="store_true", help="the one-time sealed final check")

    s = add("lint", cmd_lint, "cheap LLM-free lint (leads only)")
    s.add_argument("W")
    s.add_argument("round")

    s = add("split", cmd_split, "blind reviewer dirs, cross-family coverage, hidden traps")
    s.add_argument("W")
    s.add_argument("round")
    s.add_argument("--families", required=True, help="e.g. claude,codex")
    s.add_argument("--per-family", type=int, default=1)
    s.add_argument("--coverage", type=int, default=2)
    s.add_argument("--trap-frac", type=float, default=0.1)
    s.add_argument("--trap-min", type=int, default=3)

    s = add("review", cmd_review, "run reviewers: manual | cmd | fake")
    s.add_argument("W")
    s.add_argument("round")
    s.add_argument("--runner", default="manual", choices=["manual", "cmd", "fake"])
    s.add_argument("--cmd", action="append", default=[], help="'agent cmd' or family='agent cmd'")
    s.add_argument("--timeout", type=int, default=1800)
    s.add_argument("--fake-profile", action="append", help="name_or_family=careful|rubber|harsh|sloppy")

    s = add("seal-reviews", cmd_seal, "hash verdict files into the manifest")
    s.add_argument("W")
    s.add_argument("round")

    def score_args(s):
        s.add_argument("--threshold-human", type=float, default=0.90)
        s.add_argument("--threshold-persona", type=float, default=0.97)
        s.add_argument("--max-violations", help="e.g. impossible-promise=0,identity=1")
        s.add_argument("--voice-file", default="SOUL.md")
        s.add_argument("--rules-file", default="AGENTS.md")

    s = add("score", cmd_score, "verify custody, qualify reviewers, gate")
    s.add_argument("W")
    s.add_argument("round")
    score_args(s)

    s = add("import-verdicts", cmd_import, "score verdicts made by another tool (not gate-eligible)")
    s.add_argument("W")
    s.add_argument("round")
    s.add_argument("file")
    s.add_argument("--family")
    s.add_argument("--lang", default="ko")
    score_args(s)

    s = add("compare", cmd_compare, "paired core-set comparison of two scored rounds")
    s.add_argument("W")
    s.add_argument("ra", help="round, or comma list of repeat draws of the same persona")
    s.add_argument("rb", help="round, or comma list of repeat draws of the same persona")
    s.add_argument("--judge", choices=("all", "majority"), default="all",
                   help="all = gate consensus (default); majority = more than half of reviewers pass")
    s.add_argument("--by-family", action="store_true", help="also test each reviewer family separately")

    s = add("patch", cmd_patch, "blind patcher writes a candidate persona (never overwrites the original)")
    s.add_argument("W")
    s.add_argument("round", help="scored round whose report.md the patcher reads")
    s.add_argument("--persona", required=True, help="original persona FILE or DIR (read only)")
    s.add_argument("--out", required=True, help="new candidate dir; notes go to <out>.notes/, diff to <out>.diff")
    s.add_argument("--cmd", required=True, help="patcher agent command; instruction on stdin, cwd = temp dir")
    s.add_argument("--timeout", type=int, default=1800)
    s.add_argument("--patcher-family", help="model family of the patcher; warns if it is also a reviewer family")
    s.add_argument("--history", help="file of earlier patches and their gate results; the patcher sees it as HISTORY.md")

    s = add("gate", cmd_gate, "apply a preregistered adoption rule: ADOPT / KEEP / INVALID")
    s.add_argument("W")
    s.add_argument("--rule", required=True, help="prereg.json written before the rounds were scored")

    s = add("human", cmd_human, "blind check page for a person (step 9), or --answers to score it")
    s.add_argument("W")
    s.add_argument("round")
    s.add_argument("--against", help="earlier round for side-by-side pairs")
    s.add_argument("--pairs", type=int, default=20)
    s.add_argument("--singles", type=int, default=20, help="single replies (needs the round scored); 0 = none")
    s.add_argument("--seed", type=int)
    s.add_argument("--answers", help="JSON the person copied or saved (- = stdin)")

    s = add("demo", cmd_demo, "offline end-to-end demo (fake backend + fake reviewers)")
    s.add_argument("--out")
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        return a.fn(a) or 0
    except Refuse as e:
        sys.stderr.write("refused: %s\n" % e)
        return USAGE
