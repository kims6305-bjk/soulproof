"""Draw README figures from docs/data/measured.json (numbers are never typed here).
python3 docs/make_figures.py [lang ...]  -> docs/images/{overview,measured}.<lang>.html (+ .png when Chrome/Chromium is found)
"""
import html, json, os, shutil, subprocess, sys
from pathlib import Path

D = Path(__file__).resolve().parent
OUT = D / "images"
data = json.loads((D / "data" / "measured.json").read_text(encoding="utf-8"))
CHROME = next((c for c in [os.environ.get("CHROME"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                           shutil.which("google-chrome"), shutil.which("chromium")] if c and os.path.exists(c)), None)

BASE = """*{box-sizing:border-box;margin:0}body{width:%dpx;height:%dpx;background:#0b1220;color:#e9ecef;
font-family:%s,sans-serif;padding:52px 60px;word-break:keep-all;font-variant-ligatures:none;display:flex;flex-direction:column;justify-content:space-between}
h1{font-size:52px}h1 b{color:#22b8cf}"""
CJK = "body{word-break:normal;line-break:strict}"  # Hiragino runs wide; let CJK break between characters (kinsoku-safe)


def e(x):  # keep ' · ' groups together; '\n' in data = forced break
    return html.escape(str(x)).replace(" · ", "\u00a0·\u00a0").replace(" ~ ", "\u00a0~\u00a0").replace("κ ", "κ\u00a0").replace(" – ", "\u00a0–\u00a0").replace("\n", "<br>")


def render(name, lang, t, w, h, css, body):
    fonts = ",".join("'%s'" % f for f in t["font"])
    doc = '<!doctype html><meta charset="utf-8"><style>%s%s%s</style>%s' % (
        BASE % (w, h, fonts), css, CJK if lang in ("zh-CN", "ja") else "", body)
    page = OUT / f"{name}.{lang}.html"; page.write_text(doc, encoding="utf-8")
    if not CHROME:
        return page
    png = OUT / f"{name}.{lang}.png"
    subprocess.run([CHROME, "--headless=new", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=%d,%d" % (w, h), "--screenshot=%s" % png, page.as_uri()], check=True, capture_output=True)
    return png


OV_CSS = """.lane{display:flex;align-items:stretch}.tag{width:150px;flex:none;font-size:24px;font-weight:700;display:flex;align-items:center}
.m .tag{color:#22b8cf}.i .tag{color:#f59f00}
.box{flex:1 1 0;min-width:0;background:#131c2e;border:2px solid #22b8cf55;border-radius:16px;padding:26px 12px;text-align:center;display:flex;flex-direction:column;justify-content:center}
.i .box{border-color:#f59f0055}.box b{display:block;font-size:24px;margin-bottom:10px}.box span{font-size:17px;color:#adb5bd;text-wrap:balance}
.arr{width:26px;display:flex;align-items:center;justify-content:center;color:#868e96;font-size:22px}
.route{margin-left:150px;font-size:21px;color:#f59f00}
.stats{display:flex;gap:20px}.st{flex:1 1 0;min-width:0;background:#131c2e;border-radius:16px;padding:26px 24px}
.st em{display:block;font-style:normal;font-size:56px;font-weight:800;color:#22b8cf;margin-bottom:10px}.st span{font-size:19px;color:#ced4da;text-wrap:balance}"""
OV_CJK = ".box b{font-size:22px}.box span{font-size:15px}.st span{font-size:18px}"


def overview(lang, t):
    def lane(cls, tag, steps):
        cells = ['<div class="box"><b>%s</b><span>%s</span></div>' % tuple(e(x) for x in s.split("|", 1)) for s in steps]
        return '<div class="lane %s"><div class="tag">%s</div>%s</div>' % (cls, e(tag), '<div class="arr">→</div>'.join(cells))
    s = data["overview_stats"]
    big = [s["tests"], "%s%%" % s["calib_tuned"][1], "κ %s" % s["retest_claude"], "%d / %d" % (s["auto_patches_stopped"], s["auto_patches_stopped"])]
    stats = "".join('<div class="st"><em>%s</em><span>%s</span></div>' % (e(b), e(l)) for b, l in zip(big, t["ov_stats"]))
    body = '<h1>%s</h1>%s%s<div class="route">%s</div><div class="stats">%s</div>' % (
        e(t["ov_title"]).replace("soulproof", "<b>soulproof</b>", 1), lane("m", t["ov_measure"], t["ov_steps_m"]),
        lane("i", t["ov_improve"], t["ov_steps_i"]), e(t["ov_route"]), stats)
    return render("overview", lang, t, 1600, 900, OV_CSS + (OV_CJK if lang in ("zh-CN", "ja") else ""), body)


M_CSS = """.grid{display:grid;grid-template-columns:1fr 1fr;grid-template-rows:1fr 1fr;gap:24px;flex:1;margin:26px 0 18px;min-height:0}
.card{background:#131c2e;border-radius:18px;padding:26px 30px;display:flex;flex-direction:column;min-width:0;min-height:0}
.card h2{font-size:18px;font-weight:600;color:#868e96;letter-spacing:.02em}
.card h3{font-size:25px;margin:8px 0 16px;text-wrap:balance}
.foot{font-size:16px;color:#868e96}
.hb{display:grid;grid-template-columns:190px 1fr 64px;align-items:center;gap:16px 14px;font-size:17px;flex:1;align-content:space-around}
.hb .lab{color:#ced4da;text-align:right}
.track{position:relative;height:30px;background:#1c2740;border-radius:6px}
.val{font-weight:800;font-size:19px}
.fill{position:absolute;left:0;top:0;bottom:0;border-radius:6px}
.ci{position:absolute;top:50%;height:2px;background:#e9ecef;transform:translateY(-50%)}
.ci:before,.ci:after{content:"";position:absolute;top:-6px;width:2px;height:14px;background:#e9ecef}.ci:before{left:0}.ci:after{right:0}
.cyan{background:#22b8cf}.amber{background:#f59f00}.grey{background:#495057}
.leg{display:flex;gap:18px;font-size:16px;color:#adb5bd;margin-top:14px}.leg b{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.vb{position:relative;flex:1;display:flex;align-items:flex-end;gap:22px;padding:0 8px;border-bottom:1px solid #343a40;min-height:0}
.vb .col{flex:1;position:relative;height:100%}
.vb .bar{position:absolute;bottom:0;left:18%;right:18%;border-radius:6px 6px 0 0}
.vb .num{position:absolute;left:0;right:0;bottom:12px;text-align:center;font-weight:800;font-size:22px;color:#0b1220}
.vb .vci{position:absolute;left:50%;width:2px;background:#e9ecef}
.vb .vci:before,.vb .vci:after{content:"";position:absolute;left:-6px;width:14px;height:2px;background:#e9ecef}.vb .vci:before{top:0}.vb .vci:after{bottom:0}
.pass{position:absolute;left:0;right:0;border-top:2px dashed #ff6b6b}.pass span{position:absolute;right:0;top:-24px;color:#ff6b6b;font-size:15px}
.xl{display:flex;gap:22px;padding:8px 8px 0;font-size:15px;color:#adb5bd}.xl div{flex:1;text-align:center}
.stamp{display:inline-block;margin-left:10px;border:2px solid #ff6b6b;color:#ff6b6b;font-weight:900;font-size:15px;padding:0 8px;border-radius:5px;letter-spacing:.08em;transform:rotate(-4deg)}
.sub{margin-top:10px;font-size:15px;color:#868e96}"""


def measured(lang, t):
    tk, c, rs, kp, si = t["m_take"], data["calibration"], data["bot_rounds"], data["kappa"], data["self_improvement"]
    pct = lambda v, top: "%.2f%%" % (100.0 * v / top)

    def hbar(label, v, top, cls, ci=None, fmt="{}"):
        whisk = "" if not ci else '<div class="ci" style="left:%s;width:%s"></div>' % (pct(ci[0], top), pct(ci[1] - ci[0], top))
        return '<div class="lab">%s</div><div class="track"><div class="fill %s" style="width:%s"></div>%s</div><div class="val">%s</div>' % (
            e(label), cls, pct(v, top), whisk, e(fmt.format(v)))

    def legend(*items):
        return '<div class="leg">%s</div>' % "".join('<span><b class="%s"></b>%s</span>' % (k, e(n)) for k, n in items)

    gap = round(abs(c["tuned"]["published"] - c["tuned"]["soulproof"]), 1)
    rows = "".join(hbar("%s · %s" % (t[k], n), c[k][f], 100, cls, c[k]["ci"] if f == "soulproof" else None)
                   for k in ("tuned", "untuned") for f, cls, n in (("published", "grey", t["published"]), ("soulproof", "cyan", "soulproof")))
    card1 = '<div class="hb">%s</div>%s' % (rows, legend(("grey", t["published"]), ("cyan", t["ours"])))

    cols = []
    for i, r in enumerate(rs):
        ci = "" if not r["ci"] else '<div class="vci" style="bottom:%s;height:%s"></div>' % (pct(r["ci"][0], 100), pct(r["ci"][1] - r["ci"][0], 100))
        cols.append('<div class="col"><div class="bar %s" style="height:%s"></div>%s<div class="num">%s</div></div>'
                    % ("cyan", pct(r["human"], 100), ci, r["human"]))
    passline = '<div class="pass" style="bottom:%s"><span>%s</span></div>' % (pct(data["pass_bar"], 100), e(t["bar"]))
    card2 = '<div class="vb">%s%s</div><div class="xl">%s</div>' % (passline, "".join(cols), "".join("<div>%s</div>" % e(x) for x in t["r_labels"]))

    krows = [(k, v, "cyan") for k, v in kp["cross"].items()] + [(k + " ×2", v, "amber") for k, v in kp["retest"].items()]
    card3 = '<div class="hb">%s</div>%s' % ("".join(hbar(k, v, 1.0, cls, fmt="{:.3f}") for k, v, cls in krows),
                                             legend(("cyan", t["cross"]), ("amber", t["retest"])))

    cols = []
    for s in si:
        pair = "".join('<div class="col"><div class="bar %s" style="height:%s"></div><div class="num">%s</div></div>'
                       % (cls, pct(v, 100), v) for cls, v in (("cyan", s["baseline"]), ("amber", s["candidate"])))
        cols.append('<div class="col" style="display:flex;gap:10px">%s</div>' % pair)
    card4 = '<div class="vb">%s</div><div class="xl">%s</div>%s<div class="sub">%s</div>' % (
        "".join(cols), "".join('<div>%s<span class="stamp">%s</span></div>' % (e(x), e(s["decision"])) for x, s in zip(t["p_labels"], si)),
        legend(("cyan", t["baseline"]), ("amber", t["candidate"])), e(t["noise"]))

    gap2 = round(c["untuned"]["soulproof"] - c["untuned"]["published"], 1)
    rk = sorted(kp["retest"].values())
    takes = [tk[0].format(gap=gap, gap2=gap2), tk[1].format(bar=data["pass_bar"]), tk[2].format(k=rk[0], k2=rk[-1]), tk[3]]
    cards = "".join('<div class="card"><h2>%s</h2><h3>%s</h3>%s</div>' % (e(h), e(x), b)
                    for h, x, b in zip((t["calib"], t["rounds"], t["kappa"], t["selfimp"]), takes, (card1, card2, card3, card4)))
    body = '<h1>%s</h1><div class="grid">%s</div><div class="foot">%s</div>' % (
        e(t["title"]).replace("soulproof", "<b>soulproof</b>", 1), cards, e(t["m_foot"]))
    cjk = ".card h3{font-size:22px;margin:6px 0 10px}.hb{font-size:15px;gap:6px 12px;grid-template-columns:240px 1fr 60px}.track{height:24px}.lab{white-space:nowrap}"
    return render("measured", lang, t, 1600, 1000, M_CSS + (cjk if lang in ("zh-CN", "ja") else ""), body)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for lg in sys.argv[1:] or list(data["i18n"]):
        print(measured(lg, data["i18n"][lg]), overview(lg, data["i18n"][lg]))
