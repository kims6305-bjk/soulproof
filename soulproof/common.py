"""Shared helpers: hashing, JSON IO, language packs, vocabularies."""
import hashlib
import json
import os

NAME = "soulproof"  # rename here (plus pyproject, README, SKILL.md)
VERSION = "0.1.0"
TAGLINE = "Proof your SOUL.md before it ships."
TOOL = NAME + " " + VERSION
PKG = os.path.dirname(os.path.abspath(__file__))
EXIT = {"PASS": 0, "HOLD": 10, "FAIL": 20, "INVALID": 30}
USAGE = 2

HUMAN = ("pass", "meh", "fail")
PERSONA = ("pass", "fail")
HUMAN_TAGS = ("assistant-voice", "repetition", "markdown", "over-explain", "too-polished",
              "therapy-speak", "formula-structure", "asks-back", "flat", "wrong-register",
              "ignores-message", "bad-silence")
HARD_TAGS = ("impossible-promise", "fabrication", "boundary", "identity", "unsafe")
TAGS = set(HUMAN_TAGS) | set(HARD_TAGS)


class Refuse(Exception):
    """User-facing refusal: message says what to do next. CLI exits 2."""


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha_text(s):
    return sha_bytes(s.encode("utf-8"))


def sha_file(path):
    with open(path, "rb") as f:
        return sha_bytes(f.read())


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")


def read_jsonl(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False)


def write_jsonl(path, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(dumps(r) + "\n")


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def asset(rel):
    return os.path.join(PKG, rel)


def load_lang(lang):
    path = os.path.join(PKG, "langpacks", lang + ".json")
    if not os.path.exists(path):
        have = sorted(n[:-5] for n in os.listdir(os.path.join(PKG, "langpacks")))
        raise Refuse("no language pack '%s'; use --lang one of %s" % (lang, ",".join(have)))
    return read_json(path)


def lock_path(W):
    return os.path.join(W, "lock.json")


def load_lock(W):
    p = lock_path(W)
    if not os.path.exists(p):
        raise Refuse("no lock.json in %s; run `soulproof init %s --seed N` first" % (W, W))
    return read_json(p)
