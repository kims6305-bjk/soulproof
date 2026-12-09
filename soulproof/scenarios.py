"""R1-R3: scenario bank parsing, deterministic deal, round emission, sealed-set rules."""
import datetime
import os
import random

from .common import (Refuse, asset, load_lang, load_lock, lock_path, read_jsonl, read_text,
                     sha_text, write_json, write_jsonl)


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def parse_bank(text, source="bank"):
    """`# cat` opens a category, `//` comments, ` || ` separates user turns."""
    out, cat = [], "misc"
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("#"):
            cat = line[1:].strip() or "misc"
            continue
        turns = [t.strip() for t in line.split(" || ") if t.strip()]
        out.append({"text": line, "turns": turns, "category": cat, "source": source})
    return out


def _add(lock, items):
    known = {s["text"] for s in lock["scenarios"].values()}
    n, added = len(lock["scenarios"]), []
    for it in items:
        if it["text"] in known:
            continue
        known.add(it["text"])
        n += 1
        sid = "s%04d" % n
        lock["scenarios"][sid] = dict(it, sha256=sha_text(it["text"]))
        added.append(sid)
    return added


def deal(items, seed, lang, sealed_frac=0.2, core_frac=0.35, probe_k=3, probe_times=5):
    rng = random.Random(seed)
    lock = {"version": 1, "seed": seed, "lang": lang, "created": now(), "scenarios": {},
            "sealed": [], "core": [], "probe": [], "used_holdout": {}, "rounds": {}, "final": None}
    _add(lock, items)
    bycat = {}
    for sid, s in lock["scenarios"].items():
        bycat.setdefault(s["category"], []).append(sid)
    probe_pool = []
    for cat in sorted(bycat):
        ids = bycat[cat][:]
        rng.shuffle(ids)
        if cat == "probe":
            probe_pool += ids
            continue
        ns = int(round(len(ids) * sealed_frac))
        nc = int(round((len(ids) - ns) * core_frac))
        lock["sealed"] += ids[:ns]
        lock["core"] += ids[ns:ns + nc]
    if not probe_pool:  # no probe category: borrow from the holdout pool
        probe_pool = holdout_pool(lock)
        rng.shuffle(probe_pool)
    lock["probe"] = [{"id": "p%d" % (i + 1), "scenario": sid, "times": probe_times}
                     for i, sid in enumerate(probe_pool[:probe_k])]
    return lock


def holdout_pool(lock):
    """Every scenario not sealed/core/probe, in insertion order (deal already shuffled per cat)."""
    taken = set(lock["sealed"]) | set(lock["core"]) | {p["scenario"] for p in lock["probe"]}
    return [sid for sid in lock["scenarios"] if sid not in taken]


def fresh_holdout(lock):
    used = {sid for ids in lock["used_holdout"].values() for sid in ids}
    return [sid for sid in holdout_pool(lock) if sid not in used]


def init(W, lang="ko", seed=7, banks=(), builtin=True, bot_name=None, **kw):
    if os.path.exists(lock_path(W)):
        raise Refuse("%s already exists; the deal is made once. Use a new work dir, or "
                     "`soulproof add %s FILE` to add fresh holdout scenarios" % (lock_path(W), W))
    pack = load_lang(lang)
    items = parse_bank(read_text(asset(pack["bank"])), "bank") if builtin else []
    for b in banks:
        items += parse_bank(read_text(b), "custom")
    # ponytail: plain text swap, no Korean particle agreement (는/은) — pick a name ending in a vowel or edit the bank
    name = bot_name or pack.get("bot_name", "Yooseong")
    for it in items:
        it["text"] = it["text"].replace("{bot}", name)
        it["turns"] = [t.replace("{bot}", name) for t in it["turns"]]
    if not items:
        raise Refuse("no scenarios; drop --no-builtin or pass --bank FILE")
    lock = deal(items, seed, lang, **kw)
    os.makedirs(W, exist_ok=True)
    write_json(lock_path(W), lock)
    return lock


def add(W, path):
    lock = load_lock(W)
    added = _add(lock, parse_bank(read_text(path), "fresh"))
    write_json(lock_path(W), lock)
    return added


def emit(W, rnd, persona_sha, holdout=20, final=False):
    """Write rnd/scenarios.jsonl once. Returns rows. Re-emitting an existing round returns it."""
    lock = load_lock(W)
    spath = os.path.join(W, rnd, "scenarios.jsonl")
    if rnd in lock["rounds"]:
        if lock["rounds"][rnd]["persona_sha256"] != persona_sha:
            raise Refuse("persona.md changed since round %s was emitted; start a new round "
                         "name (e.g. the next rN) instead of resuming" % rnd)
        return read_jsonl(spath)
    sc = lock["scenarios"]

    def row(i, prefix, sid, part):
        return {"id": "%s%03d" % (prefix, i), "scenario": sid, "part": part,
                "category": sc[sid]["category"], "turns": sc[sid]["turns"]}

    if final:
        if lock.get("final") and lock["final"]["persona_sha256"] == persona_sha:
            raise Refuse("the final check already ran for this persona hash (round %s); "
                         "score that round with `soulproof score %s %s`"
                         % (lock["final"]["round"], W, lock["final"]["round"]))
        rows = [row(i + 1, "f", sid, "sealed") for i, sid in enumerate(lock["sealed"])]
        lock["final"] = {"persona_sha256": persona_sha, "emitted": now(), "round": rnd}
    else:
        fresh = fresh_holdout(lock)
        if len(fresh) < holdout:
            raise Refuse("holdout pool exhausted: need %d fresh scenarios, %d left. Use "
                         "--holdout %d or add scenarios with `soulproof add %s FILE`"
                         % (holdout, len(fresh), len(fresh), W))
        take = fresh[:holdout]
        rows = [row(i + 1, "c", sid, "core") for i, sid in enumerate(lock["core"])]
        rows += [row(i + 1, "h", sid, "holdout") for i, sid in enumerate(take)]
        for p in lock["probe"]:
            for k in range(p["times"]):
                r = row(0, "", p["scenario"], "probe")
                r["id"] = "%s-%d" % (p["id"], k + 1)
                rows.append(r)
        lock["used_holdout"][rnd] = take
    lock["rounds"][rnd] = {"persona_sha256": persona_sha, "final": bool(final),
                           "emitted": now(), "order": len(lock["rounds"])}
    write_jsonl(spath, rows)
    write_json(lock_path(W), lock)
    return rows


def sealed_problems(W, rnd, lock, stamp_shas=()):
    """R2 checks at score time. Returns list of INVALID reasons."""
    probs = []
    info = lock["rounds"].get(rnd)
    if info is None:
        return ["round %s is not in lock.json" % rnd]
    sealed_ids = set(lock["sealed"])
    rows = read_jsonl(os.path.join(W, rnd, "scenarios.jsonl"))
    if not info["final"]:
        leaked = sorted({r["scenario"] for r in rows if r["scenario"] in sealed_ids})
        if leaked:
            probs.append("tuning round %s contains sealed scenarios %s" % (rnd, ",".join(leaked)))
        return probs
    # final: sealed text must not appear in any earlier round's samples
    texts = {sid: lock["scenarios"][sid]["text"] for sid in sealed_ids}
    turns_text = {sid: [t.strip() for t in lock["scenarios"][sid]["turns"]] for sid in sealed_ids}
    for other, oinfo in lock["rounds"].items():
        if other == rnd or oinfo["order"] > info["order"]:
            continue
        seen = set()
        for s in read_jsonl(os.path.join(W, other, "samples.jsonl")):
            seen.add(" || ".join(t.strip() for t in s.get("turns", [])))
        for sid, txt in texts.items():
            if txt in seen or " || ".join(turns_text[sid]) in seen:
                probs.append("sealed scenario %s appeared in earlier round %s samples" % (sid, other))
    fin = lock.get("final") or {}
    if fin.get("round") == rnd and fin.get("persona_sha256") != info["persona_sha256"]:
        probs.append("persona hash changed after the final scenarios were emitted")
    bad = sorted(set(stamp_shas) - {info["persona_sha256"]})
    if bad:
        probs.append("persona hash changed after the final scenarios were emitted "
                     "(samples stamped with %s)" % ",".join(b[:12] for b in bad))
    return probs
