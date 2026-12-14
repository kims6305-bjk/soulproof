"""Step 9 helper: a blind check a person can do in ten minutes, and the score of their answers.

`make` writes R/human/check.html (one offline file, works on a phone) and R/human/key.json.
The page holds the questions only; which side came from which round lives in key.json.
  pair    same core scenario, reply from this round vs an earlier round, sides shuffled
  single  one reply from this round, "does this read like a person?" (half the reviewers passed)
The person presses buttons and copies or downloads one JSON blob; `score` reads it back.
"""
import hashlib
import html
import json
import os
import random
import sys

from .common import HUMAN_TAGS, Refuse, load_lock, read_json, read_jsonl, read_text, write_json, write_text
from .score import kappa, mcnemar

UI = {
    "ko": {"title": "어느 쪽이 사람 같아요?", "pair": "같은 메시지에 대한 두 답. 더 사람 같은 쪽은?",
           "single": "이 답, 실제 사람이 보낸 것 같아요?", "same": "비슷함", "yes": "사람 같다", "no": "아니다",
           "why": "왜 아니에요? (여러 개 가능, 선택)", "next": "다음", "done": "끝! 아래 결과를 복사해서 보내 주세요.",
           "copy": "복사", "save": "파일로 저장", "them": "상대", "reply": "답"},
    "en": {"title": "Which one sounds like a person?", "pair": "Two replies to the same message. Which reads more like a person?",
           "single": "Does this reply read like a real person?", "same": "about the same", "yes": "a person", "no": "not really",
           "why": "Why not? (optional, any)", "next": "next", "done": "Done. Copy the result below and send it back.",
           "copy": "copy", "save": "save file", "them": "them", "reply": "reply"},
}


def _hdir(W, rnd):
    return os.path.join(W, rnd, "human")


def _usable(s):
    return s.get("replies") and not s.get("error") and not any(s.get("silent") or [])


def _by_scenario(W, rnd):
    return {s["scenario"]: s for s in read_jsonl(os.path.join(W, rnd, "samples.jsonl"))
            if s.get("part") == "core" and _usable(s)}


def make(W, rnd, against=None, pairs=20, singles=20, seed=None):
    lang = load_lock(W).get("lang", "ko")
    rng = random.Random(seed if seed is not None else "%s|%s|%s" % (W, rnd, against))
    qs, key = [], []
    if against:
        a, b = _by_scenario(W, rnd), _by_scenario(W, against)
        shared = sorted(set(a) & set(b))
        if not shared:
            raise Refuse("%s and %s share no core scenarios" % (rnd, against))
        for sc in rng.sample(shared, min(pairs, len(shared))):
            new_left = rng.random() < 0.5
            l, r = (a[sc], b[sc]) if new_left else (b[sc], a[sc])
            qs.append({"kind": "pair", "turns": l["turns"], "A": l["replies"], "B": r["replies"]})
            key.append({"kind": "pair", "scenario": sc, "new": "A" if new_left else "B"})
    if singles:
        sp = os.path.join(W, rnd, "scores.json")
        if not os.path.exists(sp):
            raise Refuse("singles compare the person with the reviewers; score %s first (or --singles 0)" % rnd)
        cons = read_json(sp)["samples"]
        smp = {s["id"]: s for s in read_jsonl(os.path.join(W, rnd, "samples.jsonl")) if _usable(s)}
        ok = sorted(i for i in smp if i in cons and cons[i]["human"] == "pass")
        bad = sorted(i for i in smp if i in cons and cons[i]["human"] != "pass")
        half = singles // 2
        pick = rng.sample(bad, min(singles - half, len(bad)))
        pick += rng.sample(ok, min(singles - len(pick), len(ok)))
        for i in pick:
            qs.append({"kind": "single", "turns": smp[i]["turns"], "A": smp[i]["replies"]})
            key.append({"kind": "single", "sample": i, "ai_pass": cons[i]["human"] == "pass"})
    if not qs:
        raise Refuse("nothing to ask: no --against round and --singles 0")
    order = list(range(len(qs)))
    rng.shuffle(order)
    qs, key = [qs[i] for i in order], [key[i] for i in order]
    blob = json.dumps(qs, ensure_ascii=False, sort_keys=True)
    cid = hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]
    H = _hdir(W, rnd)
    write_json(os.path.join(H, "key.json"), {"check_id": cid, "round": rnd, "against": against, "questions": key})
    page = os.path.join(H, "check.html")
    write_text(page, _page(cid, qs, UI.get(lang, UI["en"])))
    return {"page": page, "check_id": cid, "pairs": sum(k["kind"] == "pair" for k in key),
            "singles": sum(k["kind"] == "single" for k in key)}


def score(W, rnd, answers_path):
    H = _hdir(W, rnd)
    key = read_json(os.path.join(H, "key.json"))
    raw = read_text(answers_path) if answers_path != "-" else sys.stdin.read()
    ans = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])  # tolerate chat text around a pasted blob
    if ans.get("check_id") != key["check_id"]:
        raise Refuse("answers are for check %s, this key is %s" % (ans.get("check_id"), key["check_id"]))
    got = ans.get("answers") or []
    new = old = same = 0
    agree_ai, agree_me, disagree, reasons = [], [], [], {}
    for i, k in enumerate(key["questions"]):
        a = got[i] if i < len(got) else None
        if not a or not a.get("v"):
            continue
        if k["kind"] == "pair":
            if a["v"] == "same":
                same += 1
            elif a["v"] == k["new"]:
                new += 1
            else:
                old += 1
        else:
            me = a["v"] == "yes"
            agree_ai.append(k["ai_pass"])
            agree_me.append(me)
            if me != k["ai_pass"]:
                disagree.append({"sample": k["sample"], "ai": "pass" if k["ai_pass"] else "not-pass",
                                 "person": "yes" if me else "no", "why": a.get("why", [])})
            for t in a.get("why", []):
                reasons[t] = reasons.get(t, 0) + 1
    n1 = len(agree_me)
    res = {"check_id": key["check_id"], "round": rnd, "against": key["against"],
           "pairs": {"new_better": new, "old_better": old, "same": same, "p": mcnemar(new, old)},
           "singles": {"n": n1, "agree": sum(1 for x, y in zip(agree_ai, agree_me) if x == y),
                       "kappa": None if not n1 else kappa(agree_ai, agree_me),
                       "person_yes": sum(agree_me), "disagree": disagree},
           "reasons": sorted(reasons.items(), key=lambda x: -x[1])}
    p = res["pairs"]
    if new + old + same:
        res["verdict"] = ("person prefers %s" % rnd if new > old and p["p"] < 0.05 else
                          "person prefers %s" % key["against"] if old > new and p["p"] < 0.05 else
                          "person hears no clear difference")
    write_json(os.path.join(H, "result.json"), res)
    return res


def _page(cid, qs, t):
    data = json.dumps({"id": cid, "q": qs, "tags": list(HUMAN_TAGS), "t": t}, ensure_ascii=False)
    data = data.replace("</", "<\\/")  # never let reply text close the script tag
    return """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>%s</title><style>
*{box-sizing:border-box}body{font:17px/1.5 system-ui,sans-serif;max-width:640px;margin:0 auto;padding:16px;color:#111}
.m{background:#eee;border-radius:12px;padding:8px 12px;margin:6px 0}.r{border:2px solid #ccc;border-radius:12px;padding:8px 12px;margin:8px 0;white-space:pre-wrap;overflow-wrap:anywhere;word-break:keep-all}
button{font:inherit;padding:10px 14px;margin:4px;border-radius:10px;border:1px solid #888;background:#fff}button.on{background:#222;color:#fff}
#p{color:#666}textarea{width:100%%;height:8em}</style>
<h3>%s</h3><div id=p></div><div id=b></div>
<script>
const D=%s,T=D.t,A=[];let i=0;
const e=(t,h)=>{const x=document.createElement(t);if(h!=null)x.textContent=h;return x};
const btn=(l,f)=>{const x=e('button',l);x.onclick=f;return x};
function show(){const b=document.getElementById('b');b.innerHTML='';
 if(i>=D.q.length){document.getElementById('p').textContent='';b.append(e('p',T.done));
  const s=JSON.stringify({check_id:D.id,answers:A});const ta=e('textarea');ta.value=s;b.append(ta,e('br'),
  btn(T.copy,()=>{ta.select();navigator.clipboard&&navigator.clipboard.writeText(s)}),
  btn(T.save,()=>{const a=e('a');a.href=URL.createObjectURL(new Blob([s],{type:'application/json'}));a.download='answers-'+D.id+'.json';a.click()}));return}
 const q=D.q[i];document.getElementById('p').textContent=(i+1)+' / '+D.q.length;
 b.append(e('p',q.kind=='pair'?T.pair:T.single));q.turns.forEach(x=>{const m=e('div',T.them+': '+x);m.className='m';b.append(m)});
 if(q.kind=='pair'){[['A',q.A],['B',q.B]].forEach(([k,r])=>{const d=e('div',k+'\\n'+r.join('\\n'));d.className='r';b.append(d)});
  b.append(btn('A',()=>go({v:'A'})),btn('B',()=>go({v:'B'})),btn(T.same,()=>go({v:'same'})))}
 else{const d=e('div',q.A.join('\\n'));d.className='r';b.append(d);
  b.append(btn(T.yes,()=>go({v:'yes'})),btn(T.no,()=>{b.append(e('p',T.why));const w=[];
   D.tags.forEach(t=>{const x=btn(t,()=>{x.classList.toggle('on');w.includes(t)?w.splice(w.indexOf(t),1):w.push(t)});b.append(x)});
   b.append(e('br'),btn(T.next,()=>go({v:'no',why:w})))}))}}
function go(a){A[i++]=a;show()}
document.onkeydown=k=>{const q=D.q[i];if(!q)return;
 if(q.kind=='pair'){if(k.key=='1')go({v:'A'});if(k.key=='2')go({v:'B'});if(k.key=='3')go({v:'same'})}
 else if(k.key=='y')go({v:'yes'})};
show();
</script>""" % (html.escape(t["title"]), html.escape(t["title"]), data)
