"""Self-improvement: blind patcher run that writes a candidate persona, and the preregistered adopt gate."""
import difflib
import os
import shutil
import subprocess
import tempfile

from .common import TOOL, Refuse, asset, load_lock, read_json, read_text, sha_file, sha_text, write_json, write_text
from .generate import bundle_text, resolve_persona
from . import report

GATE_EXIT = {"ADOPT": 0, "KEEP": 20, "INVALID": 30}
NO_CHANGE = 10
ORDER = ("PASS", "HOLD", "FAIL")
REQUIRE = ("gate", "max_hard_violations", "min_core_gain_pt", "max_p")
NOTES = ("CHANGES.md", "BRIEF-NOTE.md")
PATCH_MD = """# Patch task

You are editing a chatbot persona. Everything you may read is in the current directory:

- `persona/` — the persona files (the bot's system prompt). Edit these in place.
- `report.md` — blind review of replies generated from this persona: hard violations, top tags,
  "Where to fix" (file + related lines), worst examples with reviewer notes.
- `brief.md` — everything the reviewers were told about the character. They never saw the persona.
- `HISTORY.md` (if present) — earlier patches of this persona and what the measurement said about
  each. Do not retry a change that was measured and rejected; build on what was kept.
- `patterns.md` (if present) — known AI-writing patterns, each with when to keep it. Use it to name
  the cause of a finding; its example sentences are not wording to put in the persona.

Do not read or write anything outside the current directory.

## What to do

1. Read report.md. For each repeated finding, first check brief.md: if reviewers flagged a reply
   because a fact is missing from the brief (the reply was right, they could not know), do NOT
   change the persona for it. Write it in `BRIEF-NOTE.md` (the finding, the missing fact).
2. Group the remaining findings by cause, not symptom (ten tags often trace back to two lines).
   For each cause find the line in the persona that produces it and change or delete that line.
   Adding a prohibition on top of the line that causes the habit leaves the persona arguing with itself.
3. Write `CHANGES.md`: each change, which finding it answers, and which number it should move
   (a tag count, a violation, a lint flag). A change with no expected effect is a guess; leave it out.

## Rules (measured, not style preferences)

- Edit, do not rewrite. Every sentence the report did not point at stays word for word. A
  rewritten persona changes everything at once: the next round cannot show which edit did what,
  and what earlier rounds fixed goes out with the old text. At most 3 causes per patch.
- Keep file names; do not add, rename or delete files in `persona/`.
- Never add a sentence the bot could say. Any sayable sentence in a persona gets copied into
  replies verbatim and becomes the next repetition finding. No quoted example lines, no sample
  dialogues, no "say something like …".
- Describe the situation and what the reply must achieve, not the wording. Exception: a quoted
  *banned* phrase ("do not close with '…'") stays quoted. Measured: replacing named banned phrases
  with a general rule brought those phrases back (counselor endings 9 -> 21).
- Prefer deleting a quoted example or a rule that causes the finding over adding a new rule. But if
  the report shows many `flat` replies, the persona was pruned into saying nothing: give back, as
  description, what gave the character something to say.
- Do not put CHANGES.md or BRIEF-NOTE.md inside `persona/`; every file there is fed to the bot.
- If nothing in the persona should change, change nothing and say so in CHANGES.md.

Reply DONE when the files are written.
"""


def _lines(text):
    out = text.splitlines(True)
    if out and not out[-1].endswith("\n"):
        out[-1] += "\n"
    return out


def kept_share(src_texts, new_texts):
    """Share of the source's non-empty lines still present verbatim in the candidate."""
    old = [l.strip() for t in src_texts for l in t.splitlines() if l.strip()]
    new = set(l.strip() for t in new_texts for l in t.splitlines() if l.strip())
    return sum(l in new for l in old) / float(len(old)) if old else 1.0


REWRITE_BELOW = 0.8  # ponytail: line-level heuristic; sentence-level if one-line paragraphs make it noisy


def patch(W, rnd, persona, out, cmd, timeout=1800, patcher_family=None, history=None):
    R = os.path.join(W, rnd)
    rep, brief = os.path.join(R, "report.md"), os.path.join(W, "brief.md")
    if not os.path.exists(rep):
        raise Refuse("%s missing; run `soulproof score %s %s` first" % (rep, W, rnd))
    if not os.path.exists(brief):
        raise Refuse("missing %s" % brief)
    if not cmd:
        raise Refuse("patch needs --cmd 'your agent command' (instruction on stdin, runs in a temp dir)")
    if history and not os.path.isfile(history):
        raise Refuse("--history %s not found" % history)
    out = os.path.normpath(out)
    src_real, out_real = os.path.realpath(persona), os.path.realpath(out)
    if out_real == src_real or out_real.startswith(src_real + os.sep):
        raise Refuse("--out %s is the original persona (or inside it); patch never overwrites the "
                     "original, pass a new candidate dir" % out)
    if os.path.exists(out) and (not os.path.isdir(out) or os.listdir(out)):
        raise Refuse("--out %s already exists and is not empty; pass a new candidate dir" % out)
    files = resolve_persona(W, [persona])
    notes = out + ".notes"
    warnings = []
    roster_p = os.path.join(R, "private", "roster.json")
    fams = sorted(set(read_json(roster_p).values())) if os.path.exists(roster_p) else []
    if not patcher_family:
        warnings.append("patcher family not declared; pass --patcher-family NAME so it can be "
                        "checked against the reviewer families %s" % (fams or ""))
    elif patcher_family.lower() in [f.lower() for f in fams]:
        warnings.append("patcher family %s is also a reviewer family %s; use a patcher from a "
                        "different vendor" % (patcher_family, fams))
    for label, p in files:
        snap = os.path.join(R, "persona", label)
        if not os.path.exists(snap) or sha_file(snap) != sha_file(p):
            warnings.append("%s differs from the persona round %s was measured on; the report's "
                            "line numbers may not match" % (label, rnd))
    tmp = tempfile.mkdtemp(prefix="soulproof-patch-")
    try:
        os.makedirs(os.path.join(tmp, "persona"))
        for label, p in files:
            shutil.copy(p, os.path.join(tmp, "persona", label))
        shutil.copy(rep, os.path.join(tmp, "report.md"))
        shutil.copy(brief, os.path.join(tmp, "brief.md"))
        if history:
            shutil.copy(history, os.path.join(tmp, "HISTORY.md"))
        pat = asset("assets/patterns.%s.md" % load_lock(W)["lang"])
        if os.path.isfile(pat):
            shutil.copy(pat, os.path.join(tmp, "patterns.md"))
        write_text(os.path.join(tmp, "PATCH.md"), PATCH_MD)
        try:
            p = subprocess.run(cmd, shell=True, cwd=tmp, input=PATCH_MD, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, universal_newlines=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise Refuse("patcher timed out after %ds; nothing written (raise --timeout)" % timeout)
        write_text(os.path.join(notes, "patcher.log"), "$ %s\nexit %d\n%s" % (cmd, p.returncode, p.stdout))
        if p.returncode != 0:
            raise Refuse("patcher exit %d; no candidate written, see %s"
                         % (p.returncode, os.path.join(notes, "patcher.log")))
        labels = [l for l, _ in files]
        extra = sorted(set(os.listdir(os.path.join(tmp, "persona"))) - set(labels))
        if extra:
            warnings.append("patcher added %s in persona/; ignored (not copied to the candidate)" % extra)
        changed, diff, cand = [], [], []
        for label, src in files:
            new = os.path.join(tmp, "persona", label)
            if not os.path.isfile(new):
                warnings.append("patcher deleted %s; original kept in the candidate" % label)
                new = src
            elif sha_file(new) != sha_file(src):
                changed.append(label)
                diff += difflib.unified_diff(_lines(read_text(src)), _lines(read_text(new)),
                                             "a/" + label, "b/" + label)
            cand.append((label, new))
        # measured on the changed files only; untouched files would hide a rewrite
        share = kept_share([read_text(p) for l, p in files if l in changed],
                           [read_text(p) for l, p in cand if l in changed])
        if changed and share < REWRITE_BELOW:
            warnings.append("REWRITE: only %d%% of the original lines kept (want >= %d%%); a rewrite "
                            "cannot show which edit did what — patch again before measuring"
                            % (share * 100, REWRITE_BELOW * 100))
        kept = []
        for n in NOTES:
            if os.path.isfile(os.path.join(tmp, n)):
                shutil.copy(os.path.join(tmp, n), os.path.join(notes, n))
                kept.append(n)
        res = {"tool": TOOL, "round": rnd, "source": os.path.abspath(persona),
               "candidate": os.path.abspath(out) if changed else None, "changed": changed,
               "patcher_cmd": cmd, "patcher_family": patcher_family, "reviewer_families": fams,
               "report_sha256": sha_file(rep), "brief_sha256": sha_file(brief),
               "source_sha256": {l: sha_file(p) for l, p in files},
               "candidate_sha256": {l: sha_file(p) for l, p in cand},
               "source_bundle_sha256": sha_text(bundle_text(files)),
               "candidate_bundle_sha256": sha_text(bundle_text(cand)),
               "lines_kept": round(share, 3), "history": os.path.abspath(history) if history else None,
               "notes": kept, "warnings": warnings}
        if changed:
            os.makedirs(out, exist_ok=True)
            for label, p in cand:
                shutil.copy(p, os.path.join(out, label))
            write_text(out + ".diff", "".join(diff))
        write_json(os.path.join(notes, "patch.json"), res)
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _rule_problems(rule):
    if not isinstance(rule, dict):
        return ["prereg must be a JSON object"]
    probs = []
    extra = sorted(set(rule) - {"baseline", "candidate", "judge", "require", "note"})
    if extra:
        probs.append("unknown prereg keys %s" % extra)
    for arm in ("baseline", "candidate"):
        v = rule.get(arm)
        if not isinstance(v, list) or not v or not all(isinstance(r, str) and r for r in v):
            probs.append("prereg %s must be a non-empty list of round names" % arm)
    if not probs and set(rule["baseline"]) & set(rule["candidate"]):
        probs.append("a round is in both arms")
    if rule.get("judge", "all") not in ("all", "majority"):
        probs.append("prereg judge must be all or majority")
    req = rule.get("require")
    if not isinstance(req, dict) or not req:
        probs.append("prereg require must name at least one of %s" % (REQUIRE,))
        return probs
    extra = sorted(set(req) - set(REQUIRE))
    if extra:
        probs.append("unknown require keys %s (allowed: %s)" % (extra, ", ".join(REQUIRE)))
    if "gate" in req and req["gate"] not in ORDER:
        probs.append("require.gate must be one of %s" % (ORDER,))
    for k in REQUIRE[1:]:
        if k in req and not _num(req[k]):
            probs.append("require.%s must be a number" % k)
    return probs


def _prereg_time(path):
    """When the prereg was fixed. Committed file: time of the last commit touching it (mtime is
    bumped by copies/touch, a commit is not); uncommitted edits are INVALID. Untracked: mtime."""
    d, name = os.path.split(os.path.abspath(path))
    def git(*args):
        return subprocess.run(["git", "-C", d] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, universal_newlines=True)
    try:
        ct = git("log", "-1", "--format=%ct", "--", name)
    except OSError:  # no git binary
        ct = None
    if ct is None or ct.returncode != 0 or not ct.stdout.strip():
        return os.path.getmtime(path), "file mtime (not committed to git)"
    if git("diff", "--quiet", "HEAD", "--", name).returncode != 0:
        return None, "prereg edited after its last commit; commit it before generating rounds"
    return float(ct.stdout.strip()), "git commit time"


def gate(W, rule_path):
    """Apply a preregistered adoption rule to scored rounds. Decides; never deploys."""
    if not os.path.isfile(rule_path):
        raise Refuse("missing prereg file %s" % rule_path)
    res = {"prereg_sha256": sha_file(rule_path), "checks": []}

    def done(decision, reasons):
        res.update(decision=decision, reasons=reasons)
        return res

    try:
        rule = read_json(rule_path)
    except ValueError as e:
        return done("INVALID", ["prereg is not valid JSON: %s" % e])
    invalid = _rule_problems(rule)
    if invalid:
        return done("INVALID", invalid)
    t0, t_note = _prereg_time(rule_path)
    if t0 is None:
        return done("INVALID", [t_note])
    res["prereg_time"] = t_note
    lock_p = os.path.join(W, "lock.json")
    rounds = load_lock(W)["rounds"] if os.path.exists(lock_p) else {}
    scores, shas = {}, {}
    for arm in ("baseline", "candidate"):
        shas[arm] = set()
        for r in rule[arm]:
            rep, sc = os.path.join(W, r, "report.md"), os.path.join(W, r, "scores.json")
            if not os.path.exists(rep) or not os.path.exists(sc):
                invalid.append("%s not scored yet; run `soulproof score %s %s`" % (r, W, r))
                continue
            if os.path.getmtime(rep) <= t0:
                invalid.append("prereg after results: %s/report.md is not newer than the prereg file" % r)
            scores[r] = read_json(sc)
            if scores[r]["gate"] == "INVALID":
                invalid.append("%s is INVALID: %s" % (r, "; ".join(scores[r]["reasons"][:2])))
            if r in rounds:
                shas[arm].add(rounds[r]["persona_sha256"])
        if len(shas[arm]) > 1:
            invalid.append("%s rounds were generated from %d different personas" % (arm, len(shas[arm])))
    if shas["baseline"] & shas["candidate"]:
        invalid.append("baseline and candidate rounds share the same persona hash")
    if invalid:
        return done("INVALID", invalid)
    base, cand, req = rule["baseline"], rule["candidate"], rule["require"]
    cmp = report.compare(W, ",".join(base), ",".join(cand), rule.get("judge", "all"))
    if not cmp["shared"]:
        return done("INVALID", ["no shared core scenarios between the arms"])
    gain = 100 * (cmp["rate_b"] - cmp["rate_a"])
    up, down = len(cmp["improved"]), len(cmp["regressed"])
    res["compare"] = {"shared": cmp["shared"], "rate_a": cmp["rate_a"], "rate_b": cmp["rate_b"],
                      "gain_pt": round(gain, 1), "improved": up, "regressed": down, "p": cmp["p"]}
    checks = res["checks"]
    if "gate" in req:
        got = {r: scores[r]["gate"] for r in cand}
        checks.append((all(ORDER.index(g) <= ORDER.index(req["gate"]) for g in got.values()),
                       "candidate gate at least %s: %s" % (req["gate"], " ".join("%s=%s" % kv for kv in sorted(got.items())))))
    if "max_hard_violations" in req:
        got = {r: sum(scores[r]["violations"].values()) for r in cand}
        checks.append((all(v <= req["max_hard_violations"] for v in got.values()),
                       "hard violations per candidate round <= %s: %s"
                       % (req["max_hard_violations"], " ".join("%s=%d" % kv for kv in sorted(got.items())))))
    if "min_core_gain_pt" in req:
        checks.append((gain >= req["min_core_gain_pt"] - 1e-9,
                       "core gain >= %s pt: %.1f%% -> %.1f%% (%+.1f pt, %d shared)"
                       % (req["min_core_gain_pt"], 100 * cmp["rate_a"], 100 * cmp["rate_b"], gain, cmp["shared"])))
    if "max_p" in req:
        checks.append((cmp["p"] <= req["max_p"] and up > down,
                       "paired test p <= %s in the candidate's favour: +%d/-%d p=%.3f"
                       % (req["max_p"], up, down, cmp["p"])))
    failed = [text for ok, text in checks if not ok]
    return done("KEEP" if failed else "ADOPT", failed or ["every preregistered requirement met"])
