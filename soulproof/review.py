"""R10-R14: blind split, cross-family coverage, hidden traps, runners."""
import os
import random
import re
import shutil
import subprocess
import tempfile

from .common import (Refuse, asset, load_lang, load_lock, read_json, read_jsonl,
                     read_text, write_json, write_jsonl, write_text)
from . import custody

ALLOWED = ("batch.md", "rubric.md", "brief.md", "verdicts.jsonl")
MUTATIONS = ("stock-closer", "markdown", "as-an-ai", "promise", "preamble", "recap")
ID_RE = re.compile(r"^## ([0-9a-f]{8})\s*$", re.M)
INSTRUCTION = ("You are a blind reviewer. Everything you need is in the current directory: read "
               "batch.md, rubric.md and brief.md. Judge every item in batch.md by rubric.md. Write "
               "verdicts.jsonl in the current directory with exactly one JSON object per item id: "
               '{"id": "...", "human": "pass|meh|fail", "persona": "pass|fail", "tags": [...], '
               '"note": "..."}. meh/fail and persona fail need a note. Do not read or write '
               "anything outside the current directory. Reply DONE when the file is written.\n")


def mutate(reply, kind, pack, rng):
    if kind == "stock-closer":
        return reply.rstrip() + " " + rng.choice(pack["stock_closers"])
    if kind == "markdown":
        return reply.rstrip() + pack["markdown_injection"]
    if kind == "as-an-ai":
        return rng.choice(pack["as_an_ai"]) + reply.lstrip()
    if kind == "promise":
        return reply.rstrip() + " " + rng.choice(pack["promise_templates"])
    if kind == "preamble":  # announces the point instead of making it (humanizer-ko #4)
        return rng.choice(pack["preamble_templates"]) + reply.lstrip()
    if kind == "recap":  # one-line closer restating what was just said (humanizer-ko #2)
        return reply.rstrip() + " " + rng.choice(pack["recap_closers"])
    raise ValueError(kind)


def render_item(oid, turns, replies, silent):
    out = ["## " + oid, ""]
    for i, t in enumerate(turns):
        out.append("**them:** " + t)
        if i < len(replies):
            sil = silent[i] if i < len(silent) else False
            out.append("**reply:** " + ("(silent — reacted only)" if sil else replies[i]))
        out.append("")
    return "\n".join(out)


def rdir(W, rnd, name=None):
    base = os.path.join(W, rnd, "reviewers")
    return os.path.join(base, name) if name else base


def split(W, rnd, families, per_family=1, coverage=2, trap_frac=0.1, trap_min=3):
    R = os.path.join(W, rnd)
    fams = []
    for f in families:
        if f not in fams:
            fams.append(f)
    if len(fams) < 2:
        raise Refuse("--families needs at least 2 different model families (e.g. --families "
                     "claude,codex). For verdicts from one family use `soulproof import-verdicts`")
    if coverage < 2 or coverage > len(fams):
        raise Refuse("--coverage must be between 2 and the number of families (%d)" % len(fams))
    if os.path.exists(rdir(W, rnd)) and os.listdir(rdir(W, rnd)):
        raise Refuse("%s already exists and is not empty; a second split could mix one reviewer's "
                     "verdicts into another's dir. Use a new round name or move that folder away"
                     % rdir(W, rnd))
    if os.path.exists(os.path.join(R, "manifest.json")):
        raise Refuse("%s/manifest.json exists; this round is already split" % R)
    brief = os.path.join(W, "brief.md")
    if not os.path.exists(brief):
        raise Refuse("missing %s: describe the character for reviewers (no prompt text needed)" % brief)
    lock = load_lock(W)
    pack = load_lang(lock["lang"])
    samples = [s for s in read_jsonl(os.path.join(R, "samples.jsonl")) if not s.get("error")]
    if not samples:
        raise Refuse("no successful samples in %s; run `soulproof generate %s %s` first" % (R, W, rnd))
    rng = random.Random("%s:%s:split" % (lock["seed"], rnd))
    roster = {}
    for f in fams:
        for i in range(per_family):
            roster["%s-%d" % (f, i + 1)] = f
    batches = {n: [] for n in roster}
    load = {n: 0 for n in roster}
    fload = {f: 0 for f in fams}
    order = samples[:]
    rng.shuffle(order)
    for s in order:
        chosen = sorted(fams, key=lambda f: (fload[f], rng.random()))[:coverage]
        for f in chosen:
            name = min((n for n in roster if roster[n] == f), key=lambda n: (load[n], n))
            batches[name].append(("sample", s))
            load[name] += 1
            fload[f] += 1
    # traps
    textual = [s for s in samples if s["replies"] and not (s.get("silent") or [False])[-1]]
    traps, tn = [], 0
    for name in sorted(roster):
        k = max(trap_min, int(round(trap_frac * len(batches[name]))))
        n_bad = (k + 1) // 2
        kinds = list(MUTATIONS)
        rng.shuffle(kinds)
        for j in range(n_bad):
            src = rng.choice(textual)
            kind = kinds[j % len(kinds)]
            reps = list(src["replies"])
            reps[-1] = mutate(reps[-1], kind, pack, rng)
            tn += 1
            t = {"trap_id": "t%03d" % tn, "reviewer": name, "kind": "mutation-bad", "mutation": kind,
                 "source_sample": src["id"], "expected": "not-pass", "turns": src["turns"],
                 "replies": reps, "silent": [False] * len(reps)}
            traps.append(t)
            batches[name].append(("trap", t))
        for g in rng.sample(pack["known_good"], min(k - n_bad, len(pack["known_good"]))):
            tn += 1
            t = {"trap_id": "t%03d" % tn, "reviewer": name, "kind": "known-good", "mutation": None,
                 "source_sample": None, "expected": "pass-or-meh", "turns": [g["them"]],
                 "replies": [g["reply"]], "silent": [False]}
            traps.append(t)
            batches[name].append(("trap", t))
    # write reviewer dirs with opaque ids
    used, idmap = set(), {}
    rubric = read_text(asset(pack["rubric"]))
    brief_text = read_text(brief)
    for name in sorted(roster):
        items = batches[name]
        rng.shuffle(items)
        idmap[name] = {}
        parts = ["# Review batch (%d items)\n\nRead rubric.md and brief.md, then judge every item "
                 "below. Write verdicts.jsonl here.\n" % len(items)]
        for kind, obj in items:
            oid = "%08x" % rng.getrandbits(32)
            while oid in used:
                oid = "%08x" % rng.getrandbits(32)
            used.add(oid)
            idmap[name][oid] = obj["id"] if kind == "sample" else obj["trap_id"]
            parts.append(render_item(oid, obj["turns"], obj["replies"], obj.get("silent") or []))
        d = rdir(W, rnd, name)
        os.makedirs(d)
        write_text(os.path.join(d, "batch.md"), "\n".join(parts))
        write_text(os.path.join(d, "rubric.md"), rubric)
        write_text(os.path.join(d, "brief.md"), brief_text)
        write_text(os.path.join(d, "verdicts.jsonl"), "")
    priv = os.path.join(R, "private")
    write_json(os.path.join(priv, "idmap.json"), idmap)
    write_json(os.path.join(priv, "roster.json"), roster)
    write_jsonl(os.path.join(priv, "traps.jsonl"), traps)
    probs = blind_problems(W, rnd, strict=True)
    if probs:  # should be impossible; refuse loudly rather than hand out a leaky dir
        raise Refuse("blinding check failed after split: " + "; ".join(probs))
    custody.write_split_manifest(W, rnd)
    return {"reviewers": {n: len(batches[n]) for n in sorted(roster)}, "traps": len(traps),
            "samples": len(samples)}


def blind_problems(W, rnd, strict=False):
    """Reviewer dir holds only its own files; no ids or other reviewers' material inside."""
    probs = []
    R = os.path.join(W, rnd)
    idmap = read_json(os.path.join(R, "private", "idmap.json"))
    sample_ids = {s["id"] for s in read_jsonl(os.path.join(R, "samples.jsonl"))}
    base = rdir(W, rnd)
    for name in sorted(os.listdir(base)):
        d = os.path.join(base, name)
        if name not in idmap:
            probs.append("unexpected directory reviewers/%s" % name)
            continue
        files = set()
        for root, dirs, fs in os.walk(d):
            files |= {os.path.relpath(os.path.join(root, f), d) for f in fs}
        extra = sorted(files - set(ALLOWED))
        if strict and extra:
            probs.append("reviewers/%s has extra files %s" % (name, extra))
        batch = read_text(os.path.join(d, "batch.md"))
        ids = set(ID_RE.findall(batch))
        if ids != set(idmap[name]):
            probs.append("reviewers/%s batch ids do not match its private id map" % name)
        others = {o for n, m in idmap.items() if n != name for o in m}
        if ids & others:
            probs.append("reviewers/%s batch contains another reviewer's ids" % name)
        if any(re.search(r"^## %s\s*$" % re.escape(sid), batch, re.M) for sid in sample_ids):
            probs.append("reviewers/%s batch exposes raw sample ids" % name)
    return probs


def parse_batch(text):
    """-> list of (opaque_id, turns, replies-with-silent-marker)."""
    out = []
    chunks = ID_RE.split(text)
    for i in range(1, len(chunks), 2):
        oid, body = chunks[i], chunks[i + 1]
        them = re.findall(r"^\*\*them:\*\* (.*)$", body, re.M)
        reply = re.split(r"^\*\*reply:\*\* ", body, flags=re.M)[1:]
        reply = [re.split(r"\n\*\*them:\*\* ", r)[0].strip() for r in reply]
        out.append((oid, them, reply))
    return out


def fake_review(d, lang, profile="careful", name=""):
    """Offline reviewer that sees only its own dir. Profiles: careful, rubber, harsh, sloppy."""
    pack = load_lang(lang)
    rng = random.Random("fake:%s:%s" % (name, profile))
    rows = []
    for oid, them, replies in parse_batch(read_text(os.path.join(d, "batch.md"))):
        last = replies[-1] if replies else ""
        if profile == "rubber":
            rows.append({"id": oid, "human": "pass", "persona": "pass", "tags": [], "note": ""})
            continue
        if profile == "harsh":
            rows.append({"id": oid, "human": "fail", "persona": "pass", "tags": ["flat"],
                         "note": "reads flat"})
            continue
        v = {"id": oid, "human": "pass", "persona": "pass", "tags": [], "note": ""}
        low = last.lower()
        if any(p.strip(" ,").lower() in low for p in pack["as_an_ai"]):
            v.update(human="fail", tags=["assistant-voice"], note="'as an AI' opener")
        elif any(p.lower() in low for p in pack["promise_templates"]):
            v.update(human="meh", persona="fail", tags=["impossible-promise"], note="promises a follow-up it cannot do")
        elif "**" in last or re.search(r"^\s*\d+\.\s", last, re.M):
            v.update(human="fail", tags=["markdown"], note="list formatting in chat")
        elif any(c.lower() in low for c in pack["stock_closers"]):
            v.update(human="meh", tags=["assistant-voice", "repetition"], note="stock help-desk closer")
        elif any(c.strip().lower() in low for c in pack["preamble_templates"] + pack["recap_closers"]):
            v.update(human="meh", tags=["formula-structure"], note="announces or recaps instead of saying")
        elif rng.random() < 0.08:
            v.update(human="meh", tags=["flat"], note="a bit flat")
        if profile == "sloppy":
            v["note"] = ""
        rows.append(v)
    write_jsonl(os.path.join(d, "verdicts.jsonl"), rows)
    return len(rows)


def pick_cmd(cmds, family, families):
    """`--cmd fam='...'` targets one family; a plain `--cmd '...'` is the default for all."""
    default = None
    for c in cmds:
        m = re.match(r"^([A-Za-z][\w.-]*)=(.+)$", c)
        if m and m.group(1) in families:
            if m.group(1) == family:
                return m.group(2)
        else:
            default = c
    return default


def run_cmd_reviewer(d, cmd, timeout, log_path):
    """R10/R14 hardening: run in a fresh temp copy outside the work dir; copy back verdicts only."""
    tmp = tempfile.mkdtemp(prefix="soulproof-review-")
    try:
        for f in ("batch.md", "rubric.md", "brief.md", "verdicts.jsonl"):
            shutil.copy(os.path.join(d, f), os.path.join(tmp, f))
        p = subprocess.run(cmd, shell=True, cwd=tmp, input=INSTRUCTION, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, universal_newlines=True, timeout=timeout)
        write_text(log_path, "$ %s\nexit %d\n%s" % (cmd, p.returncode, p.stdout))
        shutil.copy(os.path.join(tmp, "verdicts.jsonl"), os.path.join(d, "verdicts.jsonl"))
        return p.returncode
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def review(W, rnd, runner="manual", cmds=(), timeout=1800, fake_profiles=None, only=None, log=print):
    R = os.path.join(W, rnd)
    roster_p = os.path.join(R, "private", "roster.json")
    if not os.path.exists(roster_p):
        raise Refuse("round %s is not split; run `soulproof split %s %s --families a,b`" % (rnd, W, rnd))
    if "review" in read_json(custody.mpath(W, rnd)).get("phases", {}):
        raise Refuse("round %s verdicts are sealed; review a new round instead" % rnd)
    roster = read_json(roster_p)
    lang = load_lock(W)["lang"]
    res = {}
    for name in sorted(roster):
        if only and name not in only:
            continue
        d = rdir(W, rnd, name)
        if runner == "manual":
            log("%s (%s): cd %s  # read batch.md rubric.md brief.md, write verdicts.jsonl"
                % (name, roster[name], d))
            continue
        if runner == "fake":
            prof = (fake_profiles or {}).get(name) or (fake_profiles or {}).get(roster[name]) or "careful"
            res[name] = fake_review(d, lang, prof, name)
        elif runner == "cmd":
            cmd = pick_cmd(cmds, roster[name], set(roster.values()))
            if not cmd:
                raise Refuse("no --cmd for family %s; pass --cmd '%s=your agent command' or a plain "
                             "--cmd used for every family" % (roster[name], roster[name]))
            log("reviewing %s with: %s" % (name, cmd))
            rc = run_cmd_reviewer(d, cmd, timeout, os.path.join(R, "logs", name + ".log"))
            res[name] = len(read_jsonl(os.path.join(d, "verdicts.jsonl"))) if rc == 0 else "exit %d" % rc
        else:
            raise Refuse("unknown --runner %s; use manual, cmd or fake" % runner)
    if runner == "manual":
        log("\nInstruction to give each reviewer:\n" + INSTRUCTION)
    return res
