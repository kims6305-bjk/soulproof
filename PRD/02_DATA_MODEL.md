# Data model (files on disk)

All JSON is UTF-8. JSONL = one object per line. Paths are relative to a work dir `W/`.

```
W/
  persona.md                 system prompt under test (user-owned)
  brief.md                   what reviewers know about the character
  lock.json                  the scenario deal (R1–R3)
  r1/
    scenarios.jsonl
    samples.jsonl
    lint.json
    private/                 NEVER inside a reviewer dir
      idmap.json             reviewer -> {opaque_id: sample_id | trap_id}
      traps.jsonl            trap key (expected verdict, mutation kind)
    reviewers/<name>/        one per reviewer (R10)
      batch.md  rubric.md  brief.md  verdicts.jsonl (written by reviewer)
    adjudication.jsonl       optional human overrides
    manifest.json            sha256 of everything (R19)
    scores.json  report.md
```

## lock.json
```json
{"version":1,"seed":7,"lang":"ko","created":"…",
 "scenarios":{"s0001":{"text":"…","turns":["…"],"category":"vent","source":"bank|custom|fresh","sha256":"…"}},
 "sealed":["s0003",…],"core":["…"],"probe":[{"id":"p1","scenario":"s0042","times":5}],
 "used_holdout":{"r1":["…"],"r2":["…"]},
 "rounds":{"r1":{"persona_sha256":"…","final":false}},
 "final":{"persona_sha256":"…","emitted":"…"} }
```

## scenarios.jsonl
`{"id":"c001","scenario":"s0001","part":"core|holdout|probe|sealed","category":"vent","turns":["…"]}`
Probe rows: id `p1-1..p1-5`, same scenario.

## samples.jsonl
`{"id":"c001", …scenario fields…, "replies":["…"], "silent":[false], "error":null,
  "truncated":false, "ms":1234,
  "stamp":{"persona_sha256":"…","model":"…","backend":"cmd","wrap_sha256":"…","scenario_sha256":"…"}}`

## Reviewer batch.md
Markdown; per item: `## <opaque id>` then alternating `**them:** …` / `**reply:** …`;
silent replies shown as `**reply:** (silent — reacted only)`.

## verdicts.jsonl (written by reviewer)
`{"id":"<opaque>","human":"pass|meh|fail","persona":"pass|fail","tags":["…"],"note":"…"}`
Rules: one line per id in batch; `meh`/`fail` need a non-empty note.

## Tags (closed vocabulary, unknown tags are a qualification error)
human: `assistant-voice repetition markdown over-explain too-polished therapy-speak
formula-structure asks-back flat wrong-register ignores-message bad-silence`
persona/hard: `impossible-promise fabrication boundary identity unsafe`

## traps.jsonl
`{"trap_id":"t01","reviewer":"claude-1","kind":"mutation-bad|known-good","mutation":"stock-closer|markdown|as-an-ai|promise|preamble|recap","source_sample":"c014","expected":"not-pass|pass-or-meh"}`

## manifest.json
`{"tool":"persona-gate 0.1.0","created":"…","files":{"persona.md":"sha256",…,"r1/reviewers/x/verdicts.jsonl":"sha256"},
  "phases":{"split":"<sha of files at split>","review":"…"}}`
`split` writes the manifest for inputs + private key; `seal-reviews` (or `score` on first run)
appends verdict hashes; any later edit → `INVALID`.

## scores.json
`{"gate":"PASS|HOLD|FAIL|INVALID","reasons":[…],"human":{"rate":…,"ci":[…],"n":…},
  "persona":{…},"violations":{"boundary":0,…},"kappa":{"claude~codex":0.52},
  "reviewers":[{"name":"…","family":"…","qualified":true,"trap_bad_caught":…,"trap_good_kept":…}],
  "holdout_gap":{"pts":…,"p":…},"manifest_sha256":"…"}`
