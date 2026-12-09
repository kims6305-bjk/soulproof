"""R19-R20: sha256 manifest written at split (inputs + private key), extended at seal (verdicts)."""
import datetime
import json
import os

from .common import TOOL, Refuse, load_lock, read_json, read_jsonl, sha_file, sha_text, write_json

LOCK_KEY = "lock.json#round"  # only the slice of lock.json this round depends on


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def lock_slice_sha(W, rnd):
    lock = load_lock(W)
    ids = sorted({r["scenario"] for r in read_jsonl(os.path.join(W, rnd, "scenarios.jsonl"))})
    sl = {"seed": lock["seed"], "lang": lock["lang"], "sealed": lock["sealed"],
          "round": lock["rounds"].get(rnd), "scenarios": {i: lock["scenarios"][i] for i in ids}}
    if lock.get("final") and lock["final"].get("round") == rnd:
        sl["final"] = lock["final"]
    return sha_text(json.dumps(sl, sort_keys=True, ensure_ascii=False))


def _walk(W, sub):
    base = os.path.join(W, sub)
    out = []
    for root, _, fs in os.walk(base):
        for f in fs:
            out.append(os.path.relpath(os.path.join(root, f), W))
    return sorted(out)


def input_files(W, rnd):
    fs = ["%s/persona.md" % rnd, "%s/scenarios.jsonl" % rnd, "%s/samples.jsonl" % rnd]
    fs += _walk(W, os.path.join(rnd, "persona"))
    fs += _walk(W, os.path.join(rnd, "private"))
    for p in _walk(W, os.path.join(rnd, "reviewers")):
        if not p.endswith("verdicts.jsonl"):
            fs.append(p)
    return [f for f in fs if os.path.exists(os.path.join(W, f))]


def verdict_files(W, rnd):
    fs = [p for p in _walk(W, os.path.join(rnd, "reviewers")) if p.endswith("verdicts.jsonl")]
    fs += [p for p in ("%s/adjudication.jsonl" % rnd, "%s/imported/verdicts.jsonl" % rnd)
           if os.path.exists(os.path.join(W, p))]
    return fs


def _phase(files):
    return sha_text("\n".join("%s %s" % (k, files[k]) for k in sorted(files)))


def mpath(W, rnd):
    return os.path.join(W, rnd, "manifest.json")


def write_split_manifest(W, rnd, files=None):
    files = {f: sha_file(os.path.join(W, f)) for f in (files or input_files(W, rnd))}
    files[LOCK_KEY] = lock_slice_sha(W, rnd)
    write_json(mpath(W, rnd), {"tool": TOOL, "created": _now(),
                               "files": files, "phases": {"split": _phase(files)}})


def seal(W, rnd):
    p = mpath(W, rnd)
    if not os.path.exists(p):
        raise Refuse("no manifest for %s; run `soulproof split` (or import-verdicts) first" % rnd)
    m = read_json(p)
    if "review" in m["phases"]:
        raise Refuse("%s is already sealed; verdicts cannot be re-sealed. Start a new round" % rnd)
    vf = {f: sha_file(os.path.join(W, f)) for f in verdict_files(W, rnd)}
    m["files"].update(vf)
    m["phases"]["review"] = _phase(vf)
    m["sealed"] = _now()
    write_json(p, m)
    return m


def verify(W, rnd):
    """Recompute every hash. Seals first if verdicts were never sealed. -> (manifest, problems)."""
    p = mpath(W, rnd)
    if not os.path.exists(p):
        return None, ["manifest.json missing for %s; run `soulproof split %s %s` first" % (rnd, W, rnd)]
    m = read_json(p)
    if "review" not in m["phases"]:
        m = seal(W, rnd)
    probs = []
    for f, h in sorted(m["files"].items()):
        if f == LOCK_KEY:
            if lock_slice_sha(W, rnd) != h:
                probs.append("hash mismatch: lock.json (this round's scenarios/deal changed after split)")
            continue
        fp = os.path.join(W, f)
        if not os.path.exists(fp):
            probs.append("file missing after sealing: %s" % f)
        elif sha_file(fp) != h:
            probs.append("hash mismatch: %s (edited after sealing)" % f)
    for f in verdict_files(W, rnd):
        if f not in m["files"] and not f.endswith("adjudication.jsonl"):
            probs.append("verdict file appeared after sealing: %s" % f)
    return m, probs
