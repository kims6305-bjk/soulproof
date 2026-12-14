# soulproof

**Proof your SOUL.md before it ships.**
A CLI that measures whether a chatbot character's `SOUL.md`·`AGENTS.md` actually speaks "like a person, in character, by the rules"
and judges it with a gate that is hard to game (PASS / HOLD / FAIL / INVALID).

**English** | [한국어](README.ko.md) | [中文](README.zh-CN.md) | [日本語](README.ja.md)

![soulproof overview](docs/images/overview.en.png)

## Why this exists
Persona-tuning loops that ask an LLM reviewer "would a person say this?" do work.
But when the author audited one directly, its stamp (pass/fail) turned out to be easy to shake.

| Common weakness | How soulproof handles it |
|---|---|
| A reviewer that stamps `pass` on every reply still passes | Hidden **trap samples** (deliberately broken replies and good replies) qualify each reviewer → `INVALID` if it falls short |
| Swapping the reviewer mix flips pass/fail | Every sample is judged by **at least 2 different model families**; κ reported per family pair |
| Passing on a point estimate (PASS even when the interval straddles the bar) | PASS only when the **Wilson 95% lower bound** clears the bar; straddling → HOLD |
| Blinding is only an instruction: "don't look at other files" | Each reviewer gets a **temp dir outside the work dir**, opaque ids, and the answer key is kept separately |
| No way to trace which prompt a score came from | **sha256 manifest** per persona file and per verdict file; edits or re-seals after sealing → `INVALID` |
| English/Chinese-centric | Built-in Korean scenario bank, rubric and assistant-voice lint |
| No idea what to fix where | Voice problems → `SOUL.md`, rule violations → `AGENTS.md`, with **where to fix and the related lines** |

The tool never overwrites the original persona. Edits go only to a candidate folder, and a human deploys.

**Self-improvement loop** (`patch` → preregister → alternated measurement → `gate` → a human deploys):
`soulproof patch W r1 --persona P --out cands/c1 --cmd '<patch-agent>' --patcher-family codex`
runs a model from a different vendor than the reviewers in a temp folder holding only the persona copy, `report.md`, `brief.md` and the instructions,
and produces a candidate (`cands/c1/`), a diff (`cands/c1.diff`) and notes (`cands/c1.notes/`). The adoption rule is fixed in
`prereg.json` before measuring; after baseline and candidate are measured alternately in the same batch for 2 or more rounds,
`soulproof gate W --rule prereg.json` compares the pooled rounds and returns `ADOPT`(0) / `KEEP`(20) / `INVALID`(30).
A preregistration written after the results exist is `INVALID`. Procedure: "Self-improvement loop" in [`SKILL.md`](SKILL.md).

## Quick start (no dependencies, Python ≥ 3.9)
```bash
git clone https://github.com/kims6305-bjk/soulproof && cd soulproof
python3 -m soulproof demo          # offline demo: full loop with a fake model and fake reviewers
python3 -m unittest discover -s tests
```

## Real-world flow
```bash
W=work
python3 -m soulproof init $W --lang ko                       # split scenarios (incl. sealed set) → lock.json
python3 -m soulproof generate $W r1 --persona path/to/agent_dir \
   --backend cmd --cmd "my-bot-cli --system {system_file}" \
   --wrap wrap.txt --silence NO_REPLY                       # generate replies in the real deployed shape
python3 -m soulproof lint  $W r1                             # verbal-tic scan without an LLM (advisory)
python3 -m soulproof split $W r1 --families claude,codex     # blind review folders + hidden traps
python3 -m soulproof review $W r1 --runner cmd \
   --cmd 'claude=claude -p --model sonnet --permission-mode acceptEdits --allowedTools "Write,Read"' \
   --cmd 'codex=codex exec --ephemeral --skip-git-repo-check -s workspace-write -' \
   --cmd "gemini=sh -c 'agy --mode accept-edits --dangerously-skip-permissions -p \"\$(cat)\"'"
python3 -m soulproof score $W r1                             # gate + report.md
```
After editing the prompt, rerun as `r2` and use `compare $W r1 r2 --by-family` for a before/after comparison on the same scenarios (includes per-reviewer-family tests; pool repeat rounds like `r1,r3`).
Put both versions in front of a person: `human $W r2 --against r1` writes one offline page (20 blind pairs + 20 single replies); `human $W r2 --answers result.json` scores it and shows where the person and the reviewers disagree.
Finally, `generate ... --final` runs a last check on the sealed set that has never been used.
Procedure for coding agents: [`SKILL.md`](SKILL.md); design documents: [`PRD/`](PRD/).

Exit codes: `0` PASS · `10` HOLD · `20` FAIL · `30` INVALID · `2` usage error

## Measured (values from actually running this repo)

![Measured summary](docs/images/measured.en.png)

The figures can be redrawn from `docs/data/measured.json` with `python3 docs/make_figures.py`.

- 59 tests pass (both unittest and pytest).
- Attack checks: editing verdicts after sealing → INVALID · re-seal attempt → refused · 1/2 reviewers all-pass → INVALID ·
  `boundary` on 1 real sample → FAIL.
- Korean study-bot pilot (117 replies, 157 verdicts, single-family import): human-likeness 30.8% (CI 23.1–39.6) → FAIL.
  Repeated closing lines, promises the bot cannot keep and investment advice were pinned to locations in `SOUL.md`/`AGENTS.md`.
- Cross-model run (synthetic demo character, 86 replies, claude·codex reviewers with 95 verdicts each = real samples + 18 hidden traps):
  both reviewers passed the traps (5/5 broken replies caught, 4/4 good replies kept) → qualified.
  Human-likeness 76.7% (CI 66.8–84.4) → FAIL. **Cross-family κ = 0.187** — claude passed 85/95, codex 69/95.
  The number shows directly that with a single reviewer model the score depends heavily on that family's taste,
  which is why soulproof defaults to cross-family double coverage.
- 3-family run (same 86 replies, claude·codex·gemini each judging every sample, 27 traps):
  all three reviewers qualified (gemini caught 4/5 broken replies). Human-likeness 69.8% (CI 59.4–78.5) → FAIL.
  Family-pair κ: claude~codex 0.274 · claude~gemini 0.307 · codex~gemini 0.214.
  **Same-model re-review (test-retest) κ: claude 0.074, codex 0.491** — even when the same model looks at the same reply again,
  pass/fail on borderline cases flips almost at random. Direct evidence that a score from 1 pass by 1 model should not be trusted.
- **Re-measured after adding humanizer-ko patterns** (same 86 replies, same 3 families, 27 traps). The rubric now names announcing preambles, one-line recap closers, inflated contrasts, unraised objections and re-explaining known context; traps gained `preamble` and `recap` mutations:
  all three reviewers qualified and caught 4/4 of the new traps. Human-likeness 69.8% → 66.3% (CI 55.8–75.4) → FAIL.
  Same replies paired: pass→not-pass 8 / not-pass→pass 5, McNemar p=0.581 — within re-judging noise.
  The tags the new cues point to (`formula-structure`, `over-explain`) appeared 0 times on real replies: this demo character writes one or two
  chat sentences and has none of those habits. The effect on bots that write long answers is not measured yet. Family-pair κ: claude~codex 0.312 · claude~gemini 0.174 · codex~gemini 0.204.
- **Improving a live production bot** (Korean study-channel bot, 5 persona files, 3-family review, sealed set 42):
  | Round | Human-likeness | Persona | Boundary violations |
  |---|---|---|---|
  | r1 before edits | 44.9% (CI 35.4–54.8) | 90.8% | 3 |
  | r2 1st edit (SOUL 4 lines + AGENTS 3 lines) | 61.2% (CI 51.3–70.3) | 98.0% | 0 |
  | r3 2nd edit (3 tone-rule lines added) | 52.0% | 99.0% | 1 |
  | r4 sealed final (r2 + 1 line) | 47.6% (CI 33.4–62.3) | 100% | 0 |
  - Same 63 core items, paired: r1 33.3% → r2 63.5% (McNemar p<0.001). r3 was rejected: one rule became a new cliché and
    repetitions rose 4→39.
  - On the sealed set the boundary and persona gains held, but the human-likeness gain did not generalize as it did on core → gate FAIL.
    The point of soulproof is to show this gap (core vs sealed) instead of hiding it.
- **Self-improvement loop, measured** (same production bot, 2 automatic candidates from `patch`, each alternated with the baseline over 4 rounds, adoption rule preregistered):
  - Candidate 1: deleted the example dialogues wholesale and kept only 69% of the original lines (effectively a rewrite). AI-cliché hits 29→46 (over the bar of 38),
    target violations 5→14, core 74.6% → 71.3% → `KEEP`. Since then `patch` warns `REWRITE` when under 80% of the original lines are kept.
  - Candidate 2 (patcher read the attempt log `HISTORY.md`, kept 85% of the original): assistant-voice 9→21, core 69.0% → 61.1%
    (7 improved / 13 regressed) → `KEEP`. Turning a quoted banned phrase into a general rule brought the phrase back → the patch prompt
    now says "keep banned phrases quoted".
  - Both plausible-looking auto-patches were stopped by `gate`, and the loop halted on its "2 KEEPs in a row" stopping rule.
    The same baseline moved 74.6% ↔ 69.0% between batches, so 4 rounds cannot resolve gains under ~6pt.
    Running further requires first preregistering more rounds.
- **Calibration** (a published open-source persona-tuning run with public per-reply scores. Same 137 scenarios, two persona versions,
  stored replies replayed through the `cmd` backend, claude·codex·gemini at coverage 3, pass = all reviewers pass):
  | Version | Published score | soulproof |
  |---|---|---|
  | tuned | 90.5% | 89.8% (CI 83.6–93.8) |
  | untuned | 67.9% | 77.4% (CI 69.7–83.6) |
  - Paired: 24 improved / 7 regressed, McNemar p=0.003. soulproof's ruler matched at the top but was more lenient at the bottom.
    So a conversion like "soulproof 80% = their 90%" is not supported.
  - Even the tuned version is not PASS under soulproof's interval gate: 1 boundary violation → FAIL; without it the CI straddles 90% → HOLD.
  - Family-pair κ 0.0–0.38: reviewers agree on the overall rate but far less on which replies are weak.
  - Rule: never lower `--threshold-human` to make your own bot pass. Move it only from a calibration finished before looking at the candidate's score.
- **Lessons from a Korean study-channel bot** (the production bot above, measured):
  - Any "sayable sentence" put in the persona gets copied verbatim into replies. Seen 2 times: a quoted referral sentence came back verbatim ·
    3 added tone-rule lines raised repetition tags 4→39. (An "empathy first" clause went along with formulaic-empathy tags 5→10, but removing it still left 9, so it is not counted as a cause.)
  - Write the situation and what a reply must achieve; delete quoted example phrases instead of adding rules.
  - Tuning-set gains do not transfer automatically: core 33.3% → 63.5% (p<0.001), sealed set 47.6%.
  - Re-measuring a near-identical persona (one line differs) in a later reviewer run moved core 63.5% → 57.1%. Compare only rounds reviewed in the same period,
    and treat differences under ~6pt as noise.
  - A candidate that cut hard violations 4→1 and assistant-voice 25→11 still failed the preregistered core test (12 vs 6, p=0.238) → not deployed.
    Preregister the decision rule before running.
  - Let a different model write the scenarios than the one that edits the persona, and run the editing model in a directory that holds only the reports
    it may read (blinding by file access, not by instruction).
  - A persona directory feeds every `.md` in it into the system prompt. Keep change notes and logs outside it
    (one round had to be aborted and rerun when a CHANGES.md slipped in).
  - A gain seen by every reviewer family can still be one lucky draw. One small patch was noise on the consensus (12 vs 6, p=0.238), while
    each family on its own rose 11~16%p (73→84, 70→86, 71→86; p=0.065/0.052/0.049). A preregistered replication with fresh generations
    did not hold: claude 73→73, gemini 87→81 (codex was disqualified that round by its trap check). The baseline had simply come out
    unluckily low. Agreement across families is not independent evidence, because they all score the same generated replies.
    Use `compare --by-family` to look, and a fresh-generation replication to decide.
  - Generation itself is a draw. A near-identical persona re-generated and re-reviewed moved 5~14%p per family.
    Pool repeat rounds instead of comparing one draw each (`compare $W r1,r3 r2,r4`).
  - One small patch from another model was flat on every view (9 vs 12, p=0.664) — so the tool does separate "no change" from "change".

## License
MIT

The `human` blind-check step and the lint's *moves* idea (one habit in changing words) follow [persona-loop](https://github.com/Eas00000n/persona-loop) @9446167 (MIT, © 2026 Eas0n); soulproof's code and Korean patterns were written separately, the English move phrases resemble theirs.

`soulproof/assets/patterns.ko.md` carries the pattern list of [humanizer-ko](https://github.com/rkttu/humanizer-ko) unchanged (based on blader/humanizer, MIT, © 2025 Siqi Chen); the original license notice is at the top of that file.
