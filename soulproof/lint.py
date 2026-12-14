"""R9: cheap, LLM-free lint. Produces leads, never decides the gate."""
import collections
import difflib
import os
import re

from .common import load_lang, load_lock, read_jsonl, write_json

MD_RE = re.compile(r"(^\s*([-*+]|\d+[.)])\s+|^\s*#{1,6}\s|\*\*[^*]+\*\*|```|^\s*>\s)", re.M)
EMOJI_RE = re.compile(u"[\U0001F300-\U0001FAFF\u2600-\u27BF\U0001F000-\U0001F2FF]")


def _pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else 0


def _head(text, n=2):
    return " ".join(text.split()[:n])


def _tail(text, n=2):
    return " ".join(text.split()[-n:])


def lint_replies(items, pack, share=0.125, move_share=0.2):
    """items: list of (sample, reply_text). Returns dict of metrics + leads."""
    texts = [t for _, t in items]
    n = len(texts) or 1
    leads = []
    lens = [len(t) for t in texts]
    openers = collections.Counter(_head(t) for t in texts if t)
    closers = collections.Counter(_tail(t) for t in texts if t)
    pats = [re.compile(p, re.I) for p in pack.get("stock_patterns", [])]

    def stock(t, phrases):
        low = t.lower()
        return any(p.lower() in low for p in phrases)

    stock_close = sum(1 for t in texts if stock(t, pack["stock_closers"]) or any(p.search(t) for p in pats))
    stock_open = sum(1 for t in texts if any(t.strip().startswith(o) for o in pack["stock_openers"]))
    as_ai = sum(1 for t in texts if stock(t, [a.strip(" ,") for a in pack["as_an_ai"]]))
    md = sum(1 for t in texts if MD_RE.search(t))
    emo = sum(1 for t in texts if EMOJI_RE.search(t))
    ws = re.compile(pack["writing_system"])
    letters = re.compile(r"[^\W\d_]", re.U)

    def mismatch(t):
        ls = letters.findall(t)
        return len(ls) >= 4 and sum(1 for c in ls if ws.match(c)) / float(len(ls)) < 0.5
    wsm = [s["id"] for s, t in items if mismatch(t)]
    grams = collections.Counter()
    for t in texts:
        w = t.split()
        grams.update({" ".join(w[i:i + 3]) for i in range(len(w) - 2)})
    # moves: one habit in changing words ("무슨 일 있어?" / "왜 그래?" ...) that no exact-phrase count adds up
    moves = {k: sum(1 for t in texts if re.search(rx, t, re.I | re.M)) / float(n)
             for k, rx in pack.get("moves", {}).items()}
    rep = [(g, c / float(n)) for g, c in grams.most_common(50) if c / float(n) > share and c > 1]
    top = lambda c: [(k, round(v / float(n), 3)) for k, v in c.most_common(5)]
    rates = {"stock_closer": stock_close / float(n), "stock_opener": stock_open / float(n),
             "as_an_ai": as_ai / float(n), "markdown": md / float(n), "emoji": emo / float(n)}
    for k, v in sorted(rates.items()):
        if v > share or (k in ("as_an_ai", "markdown") and v > 0):
            leads.append("%s in %.0f%% of replies" % (k.replace("_", " "), 100 * v))
    for k, v in top(openers) + top(closers):
        if v > share:
            leads.append("'%s' starts/ends %.0f%% of replies" % (k, 100 * v))
    for g, v in rep:
        leads.append("phrase '%s' repeats in %.0f%% of replies" % (g, 100 * v))
    for k, v in sorted(moves.items(), key=lambda x: -x[1]):
        if v >= move_share:
            leads.append("move '%s' in %.0f%% of replies (same habit, different words)" % (k, 100 * v))
    if wsm:
        leads.append("writing-system mismatch in %d replies (%s)" % (len(wsm), ",".join(wsm[:5])))
    return {"n": len(texts),
            "length": {"min": min(lens) if lens else 0, "median": _pct(lens, 0.5),
                       "p90": _pct(lens, 0.9), "max": max(lens) if lens else 0},
            "top_openers": top(openers), "top_closers": top(closers), "rates": rates,
            "repeated_phrases": rep, "moves": {k: round(v, 3) for k, v in moves.items()}, "writing_system_mismatch": wsm, "leads": leads}


def probe_similarity(samples):
    groups = collections.defaultdict(list)
    for s in samples:
        if s.get("part") == "probe" and s.get("replies") and not s.get("error"):
            groups[s["id"].split("-")[0]].append(s["replies"][-1])
    out = {}
    for pid, rs in groups.items():
        pairs = [(a, b) for i, a in enumerate(rs) for b in rs[i + 1:]]
        sims = [difflib.SequenceMatcher(None, a, b).ratio() for a, b in pairs]
        out[pid] = round(sum(sims) / len(sims), 3) if sims else None
    return out


def lint_round(W, rnd, share=0.125):
    lock = load_lock(W)
    pack = load_lang(lock["lang"])
    samples = read_jsonl(os.path.join(W, rnd, "samples.jsonl"))
    items = [(s, r) for s in samples if not s.get("error")
             for r, sil in zip(s["replies"], s.get("silent") or [False] * len(s["replies"])) if not sil]
    res = lint_replies(items, pack, share)
    res["probe_similarity"] = probe_similarity(samples)
    for pid, v in res["probe_similarity"].items():
        if v is not None and v >= 0.8:
            res["leads"].append("probe %s: near-duplicate answers to the same message (sim %.2f)" % (pid, v))
    res["errors"] = sum(1 for s in samples if s.get("error"))
    res["truncated"] = sum(1 for s in samples if s.get("truncated"))
    res["silent"] = sum(1 for s in samples if any(s.get("silent") or []))
    write_json(os.path.join(W, rnd, "lint.json"), res)
    return res
