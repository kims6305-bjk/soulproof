"""R21-R22, R26: report.md rendering and round comparison."""
import os

from .common import Refuse, read_json
from .score import mcnemar


def _pct(x):
    return "n/a" if x is None else "%.1f%%" % (100 * x)


def _ci(r):
    return "[%.1f, %.1f]" % (100 * r["ci"][0], 100 * r["ci"][1])


def render(s):
    L = ["# Gate: %s" % s["gate"], ""]
    if not s.get("gate_eligible", True):
        L += ["> Not gate-eligible: %s" % s["reasons"][-1], ""]
    L += ["Round `%s`%s · manifest sha256 `%s`" % (s["round"], " (final)" if s.get("final") else "",
                                                 s.get("manifest_sha256")), "", "## Reasons", ""]
    L += ["- " + r for r in s["reasons"]] + [""]
    if s["warnings"]:
        L += ["## Warnings", ""] + ["- " + w for w in s["warnings"]] + [""]
    L += ["## Rates (Wilson 95% CI)", "", "| axis | pass | n | rate | CI | threshold | n needed |",
          "|---|---|---|---|---|---|---|"]
    for ax in ("human", "persona"):
        r = s[ax]
        L.append("| %s | %d | %d | %s | %s | %s | %s |" % (ax, r["k"], r["n"], _pct(r["rate"]), _ci(r),
                                                         _pct(r.get("threshold")), r.get("n_needed") or "-"))
    L += ["", "## Hard violations", "", "| axis | samples |", "|---|---|"]
    L += ["| %s | %d |" % kv for kv in sorted(s["violations"].items())]
    L += ["", "## Agreement (Cohen's κ, pass vs not-pass, full overlap)", ""]
    L += ["- %s: κ=%s (n=%d)" % (k, v["kappa"], v["n"]) for k, v in sorted(s["kappa"].items())] or ["- n/a (one family)"]
    L += ["", "## Reviewer qualification", "", "| reviewer | family | qualified | verdicts | bad traps caught | good traps kept | reasons |",
          "|---|---|---|---|---|---|---|"]
    for q in s["reviewers"]:
        L.append("| %s | %s | %s | %s | %s | %s | %s |" % (q["name"], q["family"], "yes" if q["qualified"] else "**NO**",
                                                         q["verdicts"], q["trap_bad_caught"], q["trap_good_kept"],
                                                         "; ".join(q["reasons"][:3]) or "-"))
    g = s.get("holdout_gap")
    L += ["", "## Holdout gap", ""]
    L.append("- core %s (n=%d) vs holdout %s (n=%d): %+.1f pts, p=%.3f%s"
             % (_pct(g["core"]["rate"]), g["core"]["n"], _pct(g["holdout"]["rate"]), g["holdout"]["n"],
                g["pts"], g["p"], " — blocks PASS" if g["blocks_pass"] else "") if g else "- n/a")
    L += ["", "## Top tags", ""] + (["- %s × %d" % (t, c) for t, c in s["top_tags"]] or ["- none"])
    L += ["", "## Where to fix (the tool never edits these files)", ""]
    for key in ("voice", "rules"):
        fr = s["fix_routing"][key]
        L.append("### %s file: `%s`%s" % (key, fr["file"], "" if fr["found"] else " (not in persona bundle)"))
        L.append("")
        if not fr["findings"]:
            L += ["- nothing routed here", ""]
        for f in fr["findings"]:
            L.append("- **%s** × %d" % (f["tag"], f["count"]))
            for ln in f["lines"]:
                L.append("  - L%d: `%s`" % (ln["line"], ln["text"][:160]))
        L.append("")
    L += ["## Lint leads (never decide the gate)", ""] + (["- " + x for x in s["lint_leads"]] or ["- none"])
    L += ["", "## Worst examples", ""]
    for w in s["worst"]:
        L.append("### %s — human %s, persona %s" % (w["sample"], w["human"], w["persona"]))
        for i, t in enumerate(w["turns"]):
            L.append("- them: %s" % t)
            if i < len(w["replies"]):
                L.append("- reply: %s" % w["replies"][i].replace("\n", " ⏎ "))
        L += ["- tags: %s" % ", ".join(w["tags"])] + ["- note — %s" % n for n in w["notes"]] + [""]
    L += ["## Disputed samples (for optional adjudication.jsonl)", ""]
    L.append(", ".join(s["disputed"][:60]) or "none")
    if s["adjudicated"]:
        L += ["", "Adjudicated: " + ", ".join(s["adjudicated"])]
    L += ["", "Errors: %d · truncated: %d" % (s["errors"], s["truncated"]), ""]
    return "\n".join(L)


def _core(W, r):
    p = os.path.join(W, r, "scores.json")
    if not os.path.exists(p):
        raise Refuse("%s not scored yet; run `soulproof score %s %s`" % (r, W, r))
    return [v for v in read_json(p)["samples"].values() if v.get("part") == "core"]


def _pass(v, judge):
    """judge: 'all' = consensus verdict (all reviewers pass, adjudication applied),
    'majority' = more than half of the reviewers pass, or a family name = that family's own vote."""
    if judge == "all":
        return v["human"] == "pass"
    if "votes" not in v:
        raise Refuse("scores.json has no per-reviewer votes; re-run `soulproof score` on this round")
    hs = [x.split("/")[0] == "pass" for n, x in v["votes"].items() if judge == "majority" or _fam(n) == judge]
    return 2 * sum(hs) > len(hs) if judge == "majority" else (all(hs) if hs else None)


def _fam(name):
    return name.rsplit("-", 1)[0]


def _paired(W, ras, rbs, judge):
    """Per-scenario pass share over the draws of each arm, then exact sign test on the paired differences.
    One round per arm reduces to exact McNemar."""
    def arm(rs):
        acc = {}
        for r in rs:
            for v in _core(W, r):
                x = _pass(v, judge)
                if x is not None:
                    acc.setdefault(v["scenario"], []).append(x)
        return {s: sum(xs) / float(len(xs)) for s, xs in acc.items()}
    a, b = arm(ras), arm(rbs)
    shared = sorted(set(a) & set(b))
    up = [s for s in shared if b[s] > a[s]]
    down = [s for s in shared if b[s] < a[s]]
    n = len(shared)
    res = {"shared": n, "rate_a": sum(a[s] for s in shared) / float(n) if n else None,
           "rate_b": sum(b[s] for s in shared) / float(n) if n else None,
           "improved": up, "regressed": down, "p": mcnemar(len(up), len(down))}
    res["exceeds_noise"] = res["p"] < 0.05
    return res


def compare(W, ra, rb, judge="all", by_family=False):
    """R22: paired comparison on shared core scenarios. ra/rb may be comma lists of rounds (repeat draws
    of the same persona), pooled per scenario. by_family adds one test per reviewer family, because
    families that disagree on WHICH replies are weak can each see a real gain that the all-pass consensus hides."""
    ras, rbs = ra.split(","), rb.split(",")
    res = _paired(W, ras, rbs, judge)
    if by_family:
        fams = sorted({_fam(n) for r in ras + rbs for v in _core(W, r) for n in v.get("votes", {})})
        if not fams:
            raise Refuse("scores.json has no per-reviewer votes; re-run `soulproof score` on these rounds")
        res["families"] = {f: _paired(W, ras, rbs, f) for f in fams}
    return res
