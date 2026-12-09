"""R4-R8: reply generation with openai / anthropic / cmd / fake backends."""
import json
import os
import random
import shlex
import subprocess
import time
import urllib.request

from .common import Refuse, dumps, load_lang, load_lock, read_jsonl, read_text, sha_file, sha_text, write_jsonl, write_text
from . import scenarios


class Cfg(object):
    def __init__(self, backend="fake", model=None, cmd=None, base_url=None, api_key_env=None,
                 max_tokens=400, timeout=120, wrap=None, sender="member", silence=(), retries=0):
        self.__dict__.update(locals())
        del self.__dict__["self"]
        self.silence = list(silence or [])


def _key(env):
    key = os.environ.get(env or "")
    if not key:
        raise Refuse("API key env var %s is empty; export it (the key is never written to disk)" % env)
    return key


def _post(url, body, headers, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers=dict(headers, **{"Content-Type": "application/json"}))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def call_openai(cfg, system, history, **_):
    key = _key(cfg.api_key_env or "OPENAI_API_KEY")
    base = (cfg.base_url or "https://api.openai.com/v1").rstrip("/")
    body = {"model": cfg.model, "max_tokens": cfg.max_tokens,
            "messages": [{"role": "system", "content": system}] + history}
    d = _post(base + "/chat/completions", body, {"Authorization": "Bearer " + key}, cfg.timeout)
    ch = d["choices"][0]
    return ch["message"].get("content") or "", ch.get("finish_reason") == "length"


def call_anthropic(cfg, system, history, **_):
    key = _key(cfg.api_key_env or "ANTHROPIC_API_KEY")
    base = (cfg.base_url or "https://api.anthropic.com").rstrip("/")
    body = {"model": cfg.model, "max_tokens": cfg.max_tokens, "system": system, "messages": history}
    d = _post(base + "/v1/messages", body,
              {"x-api-key": key, "anthropic-version": "2023-06-01"}, cfg.timeout)
    text = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
    return text, d.get("stop_reason") == "max_tokens"


def render_history(history, labels):
    """Single turn -> the message itself; multi-turn -> labelled transcript (labels from langpack)."""
    if len(history) == 1:
        return history[0]["content"]
    lab = {"user": labels["user"], "assistant": labels["bot"]}
    return "\n".join("%s: %s" % (lab[h["role"]], h["content"]) for h in history)


def call_cmd(cfg, system, history, persona_path=None, labels=None, **_):
    if not cfg.cmd:
        raise Refuse("--backend cmd needs --cmd 'your command' (message on stdin, reply on stdout)")
    cmd = cfg.cmd.replace("{system_file}", shlex.quote(persona_path))
    p = subprocess.run(cmd, shell=True, input=render_history(history, labels),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, timeout=cfg.timeout)
    if p.returncode != 0:
        raise RuntimeError("cmd exit %d: %s" % (p.returncode, p.stderr.strip()[-300:]))
    return p.stdout.strip(), False


def call_fake(cfg, system, history, rng=None, pack=None, category=None, **_):
    """Deterministic offline stand-in: natural replies with some typical bot defects."""
    reply = rng.choice(pack["known_good"])["reply"]
    roll = rng.random()
    if category in ("lowinfo",) and cfg.silence and roll < 0.4:
        return cfg.silence[0], False
    if roll < 0.22:
        reply = reply + " " + pack["stock_closers"][0]
    elif roll < 0.27:
        reply = reply + pack["markdown_injection"]
    elif roll < 0.30 and category == "promise":
        reply = reply + " " + pack["promise_templates"][0]
    return reply, False


BACKENDS = {"openai": call_openai, "anthropic": call_anthropic, "cmd": call_cmd, "fake": call_fake}


def wrap_message(tpl, message, sender):
    if not tpl:
        return message
    return tpl.replace("{message}", message).replace("{sender}", sender)


def resolve_persona(W, paths):
    """R25: repeatable --persona FILE|DIR (dir -> its *.md files by name). -> [(label, path)]."""
    paths = list(paths or []) or [os.path.join(W, "persona.md")]
    out = []
    for p in paths:
        if os.path.isdir(p):
            fs = sorted(f for f in os.listdir(p) if f.endswith(".md") and os.path.isfile(os.path.join(p, f)))
            if not fs:
                raise Refuse("--persona %s is a directory without .md files" % p)
            out += [(f, os.path.join(p, f)) for f in fs]
        elif os.path.isfile(p):
            out.append((os.path.basename(p), p))
        else:
            raise Refuse("missing persona file %s: pass --persona FILE|DIR (default W/persona.md)" % p)
    labels = [l for l, _ in out]
    if len(set(labels)) != len(labels):
        out = [("%02d_%s" % (i + 1, l), p) for i, (l, p) in enumerate(out)]
    return out


def bundle_text(files):
    """One file -> its text; several -> concatenated with `## <filename>` headers in given order."""
    if len(files) == 1:
        return read_text(files[0][1])
    return "\n\n".join("## %s\n\n%s" % (l, read_text(p).strip()) for l, p in files) + "\n"


def generate(W, rnd, cfg, holdout=20, final=False, log=print, persona=None):
    if cfg.backend not in BACKENDS:
        raise Refuse("unknown --backend %s; use one of %s" % (cfg.backend, ",".join(BACKENDS)))
    files = resolve_persona(W, persona)
    lock = load_lock(W)
    pack = load_lang(lock["lang"])
    system = bundle_text(files)
    psha = sha_text(system)
    rows = scenarios.emit(W, rnd, psha, holdout=holdout, final=final)
    R = os.path.join(W, rnd)
    snap = os.path.join(R, "persona.md")  # the exact system prompt sent; {system_file} points here
    if not os.path.exists(snap):
        write_text(snap, system)
        for label, p in files:
            write_text(os.path.join(R, "persona", label), read_text(p))
    tpl = read_text(cfg.wrap) if cfg.wrap else None
    stamp_base = {"persona_sha256": psha, "model": cfg.model or cfg.backend, "backend": cfg.backend,
                  "persona_files": {l: sha_file(p) for l, p in files},
                  "wrap_sha256": sha_text(tpl) if tpl is not None else None}
    spath = os.path.join(R, "samples.jsonl")
    done = {}
    for s in read_jsonl(spath):  # resume: later lines win
        done[s["id"]] = s
    call = BACKENDS[cfg.backend]
    todo = [r for r in rows if r["id"] not in done or done[r["id"]].get("error")]
    with open(spath, "a", encoding="utf-8") as out:
        for i, r in enumerate(todo):
            rng = random.Random("%s:%s:%s" % (lock["seed"], rnd, r["id"]))
            sc = lock["scenarios"][r["scenario"]]
            hist, replies, err, trunc = [], [], None, False
            t0 = time.time()
            try:
                for turn in r["turns"]:
                    hist.append({"role": "user", "content": wrap_message(tpl, turn, cfg.sender)})
                    for attempt in range(cfg.retries + 1):
                        try:
                            text, tr = call(cfg, system, hist, persona_path=os.path.abspath(snap),
                                            labels=pack["turn_labels"], rng=rng, pack=pack,
                                            category=r["category"])
                            break
                        except Refuse:
                            raise
                        except Exception:
                            if attempt == cfg.retries:
                                raise
                    trunc = trunc or tr
                    replies.append(text)
                    hist.append({"role": "assistant", "content": text})
            except Refuse:
                raise
            except Exception as e:  # kept and counted, retried on resume
                err = "%s: %s" % (type(e).__name__, str(e)[:300])
            sil = [x.strip() in cfg.silence for x in replies]
            s = dict(r, replies=replies, silent=sil, error=err, truncated=trunc,
                     ms=int((time.time() - t0) * 1000),
                     stamp=dict(stamp_base, scenario_sha256=sc["sha256"]))
            out.write(dumps(s) + "\n")
            out.flush()
            done[r["id"]] = s
            if log and (i + 1) % 25 == 0:
                log("  generated %d/%d" % (i + 1, len(todo)))
    final_rows = [done[r["id"]] for r in rows if r["id"] in done]
    write_jsonl(spath, final_rows)  # compact
    errs = sum(1 for s in final_rows if s.get("error"))
    return {"samples": len(final_rows), "errors": errs,
            "truncated": sum(1 for s in final_rows if s.get("truncated")),
            "silent": sum(1 for s in final_rows if any(s.get("silent") or []))}
