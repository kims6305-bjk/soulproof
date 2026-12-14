---
name: soulproof
description: Use when checking whether a chatbot persona (SOUL.md / AGENTS.md / system prompt) reads like a person before it ships. Runs a blind, cross-family, trap-checked review and returns PASS / HOLD / FAIL / INVALID.
---

# soulproof — Proof your SOUL.md before it ships.

Stdlib-only Python CLI (`python3 -m soulproof …`, or `soulproof` / `sproof` after `pip install .`).
It **diagnoses**; it never overwrites your persona; `patch` writes a candidate. A human deploys.

Exit codes: `0` PASS · `10` HOLD (needs more samples) · `20` FAIL · `30` INVALID (custody or
reviewer problem — the number means nothing) · `2` usage error / refusal (message says what to do).
`gate`: `0` ADOPT · `20` KEEP · `30` INVALID. `patch`: `0` candidate written · `10` patcher changed nothing.

## The loop, step by step

Work dir `W/` holds `lock.json`, `brief.md`, and one folder per round (`r1/`, `r2/`, …).

1. **Brief.** Write `W/brief.md`: who the character is, in a few plain sentences (what reviewers
   may know). Do not paste the system prompt.

2. **Deal scenarios once.**
   `soulproof init W --lang ko --seed 7 [--bank my_cases.txt]`
   Bank format: `# category` lines, one message per line, ` || ` between turns, `//` comments.
   ~20% is sealed for the final check, a core set is fixed across rounds, holdout is a fresh
   slice per round, probe messages are asked several times.

3. **Generate a tuning round.** Persona = one file or a bundle (repeatable, dirs allowed):
   `soulproof generate W r1 --persona ./agent/ --backend cmd --cmd 'my-bot --system {system_file}' --silence NO_REPLY`
   - `--backend openai|anthropic --model M --api-key-env NAME` (key read from that env var only)
   - `--wrap wrap.txt` with `{message}` / `{sender}` to mimic production framing
   - Interrupted? Re-run the same command; it resumes and retries errored samples.
   - Holdout dry? It refuses with the count; use a smaller `--holdout` or `soulproof add W more.txt`.

4. **Lint (free, no LLM).** `soulproof lint W r1` → stock closers, markdown, repeated phrases,
   near-duplicate probe answers, and *moves* (one habit in changing words: asks-why, either-or,
   bounce-back, invite-more, soothe, steps; a lead at >= 20% of replies). Leads only; never the verdict.

5. **Split for blind review.** At least two different model families:
   `soulproof split W r1 --families claude,codex`
   Each `W/r1/reviewers/<name>/` holds only `batch.md rubric.md brief.md verdicts.jsonl`, with
   opaque ids and hidden trap items. The id map and trap key live in `W/r1/private/` and are hashed
   into `manifest.json` now. Never show `private/` or another reviewer's folder to a reviewer.

6. **Review.** Either:
   - built-in runner (each reviewer dir is copied to a fresh temp dir outside `W`, the agent runs
     there with the instruction on stdin, and only `verdicts.jsonl` is copied back):
     ```
     soulproof review W r1 --runner cmd \
       --cmd "claude=claude -p --model sonnet --permission-mode acceptEdits --allowedTools 'Write,Read'" \
       --cmd "codex=codex exec --ephemeral --skip-git-repo-check -s workspace-write -" \
       --cmd "gemini=sh -c 'agy --mode accept-edits --dangerously-skip-permissions --model gemini-4-neon-medium -p \"\$(cat)\"'"
     ```
     (`family=command` targets one family; a plain `--cmd '…'` applies to all. CLIs that take the
     prompt only as an argument, like `agy -p`, are wrapped with `sh -c '… -p "$(cat)"'`.
     For 3 families use `split --families claude,codex,gemini --coverage 3`.)
   - manual: `soulproof review W r1` prints each folder and the instruction; humans or other agents
     fill `verdicts.jsonl` inside their own folder only.

7. **Seal and score.**
   `soulproof seal-reviews W r1` (optional — `score` seals on first run), then
   `soulproof score W r1 [--threshold-human 0.90 --threshold-persona 0.97 --voice-file SOUL.md --rules-file AGENTS.md]`
   Read `W/r1/report.md`: gate + reasons, Wilson CIs, κ per family pair, reviewer qualification
   (rubber-stampers are disqualified by traps), hard violations, holdout gap, worst examples,
   and **Where to fix**: voice findings → `SOUL.md` lines, rule findings → `AGENTS.md` lines.

8. **Edit, then new round.** Change the persona files (human-approved), run steps 3–7 as `r2`,
   then `soulproof compare W r1 r2 --by-family` — paired test on the core set says whether the change
   beats noise, on the gate consensus and per reviewer family (`--judge majority` for a majority vote).
   Comma-join repeat rounds of one persona to pool generation draws: `compare W r1,r3 r2,r4`.

9. **Final check (once per persona hash).**
   `soulproof generate W final --final …`, then split / review / score as above. The final round
   uses the sealed set and is INVALID if any sealed message leaked into an earlier round or the
   persona changed after emission.

## Self-improvement loop (patch → prereg → alternate → gate → human deploy)

`P` = the live persona (FILE or DIR), `r1` = a scored round generated from it.

1. **Patch into a candidate.** The patcher must be a different vendor than every reviewer family.
   ```
   soulproof patch W r1 --persona P --out cands/c1 --patcher-family codex \
     --cmd "codex exec --ephemeral --skip-git-repo-check -s workspace-write -"
   ```
   The agent runs in a temp dir outside `W` that holds only `persona/` (a copy), `report.md`,
   `brief.md`, `patterns.md` (Korean only: AI-writing patterns from humanizer-ko, MIT) and `PATCH.md` (the instruction, also on stdin). It cannot see `private/`, other
   rounds or reviewer dirs. Afterwards:
   - `cands/c1/` — the full candidate bundle (same file names; added files are ignored)
   - `cands/c1.diff` — unified diff against `P`
   - `cands/c1.notes/` — `CHANGES.md`, `BRIEF-NOTE.md`, `patch.json` (source and candidate hashes), `patcher.log`

   Refused (exit 2) if `--out` is `P`, is inside `P`, or already has files. Exit 10 = no persona
   file changed; read `BRIEF-NOTE.md`. A `REWRITE` warning (under 80% of the changed files' lines
   kept) means the patcher rewrote instead of editing: do not measure it, patch again. Measured
   case: a candidate that kept 69% of SOUL.md lost on every number to the one-line edit it replaced.
   Pass `--history HISTORY.md` from the second patch on (step 7).
2. **Read `BRIEF-NOTE.md` before measuring.** It lists findings caused by a fact missing from
   `brief.md` (reviewers see only the brief). If you change the brief, the measurement changed:
   re-run every arm under the new brief; old rounds are not comparable.
3. **Preregister, before generating the comparison rounds.** Write `prereg.json`:
   ```json
   {"baseline": ["r2", "r4"], "candidate": ["r3", "r5"], "judge": "all",
    "require": {"gate": "HOLD", "max_hard_violations": 1, "min_core_gain_pt": 6, "max_p": 0.10}}
   ```
   - `gate` — worst allowed `score` gate of each candidate round (`PASS` < `HOLD` < `FAIL`).
     This is the **absolute** bar (PASS = the human-likeness line, e.g. 90%). To adopt on relative
     improvement alone, use `"FAIL"` (no floor) and let `min_core_gain_pt` decide.
   - `max_hard_violations` — per candidate round, sum of the report's hard-violation table
   - `min_core_gain_pt` — pooled core pass rate, candidate minus baseline, in points
   - `max_p` — the paired test of `compare baseline candidate`, and improved > regressed
   - `judge` — `all` (default) or `majority`, as in `compare`. `require` needs at least one key;
     an unknown key is INVALID.
4. **Alternate in one batch.** Same brief, same reviewers, same period, at least 2 rounds per arm:
   `generate W r2 --persona P`, `generate W r3 --persona cands/c1`, `r4` = `P`, `r5` = `cands/c1`;
   then split / review / score each. Do not decide on one round per arm.
5. **Gate.** `soulproof gate W --rule prereg.json` prints the prereg sha256, each requirement, and
   `ADOPT` / `KEEP` / `INVALID`. The prereg time is the last git commit touching the file (commit
   it before generating; uncommitted edits are INVALID), or its mtime if it is not in git.
   INVALID when a round's `report.md` is not newer than that time ("prereg after results"), a round is unscored or itself INVALID, an arm mixes personas,
   or both arms have the same persona hash. Editing the prereg after scoring makes it INVALID.
6. **Human deploys.** `gate` copies nothing. On ADOPT, show the human the diff, `CHANGES.md` and
   the gate output. On KEEP, patch again from the newest baseline report into a new `--out`.
7. **Go again, with memory.** Append to `HISTORY.md` after every gate: the candidate, its
   `CHANGES.md` (each change and the number it was meant to move), the gate decision, and which
   numbers actually moved. Pass it with `--history` so the next patch does not retry a rejected
   idea. After ADOPT the winner becomes `P`; the next patch starts from the winner's own rounds.
   A change whose number did not move is reverted in the next patch, not kept as decoration.
8. **Stop** when one of these holds, and say which:
   - the gate passes on the absolute bar (`"gate": "PASS"`) in two rounds in a row;
   - the last two candidates were both KEEP: this measurement can no longer see what you change
     (a statement about the ruler, not "the persona cannot improve");
   - the holdout stops following the core (core rises, holdout does not): further patches fit the core;
   - six patches without ADOPT: the character is underspecified — go back to the human, not more rules.
   Then run the sealed final check once (`generate --final`) and report that, not the tuning rounds.
9. **Put it in front of a person.** Reviewers share blind spots. Every few patches, and before
   deploying, show a person ~20 pairs (same message, baseline vs candidate reply, sides shuffled,
   unlabeled) and count which reads more like a person. If the person disagrees with the gate,
   the person wins and the disagreement goes into `brief.md`.
   `soulproof human W r3 --against r1` writes `r3/human/check.html` (one offline file, phone-friendly:
   20 shuffled pairs + 20 single replies, half of them reviewer-passed; nothing on the page says which
   round is which, the answer key is `key.json`). The person copies or saves the result JSON;
   `soulproof human W r3 --answers FILE` prints new-vs-old (exact sign test), person-vs-reviewer
   agreement (κ) with each disagreement, and the person's reasons. `--singles 0` if r3 is not scored.

## Other entry points

- `soulproof import-verdicts W pilot verdicts.jsonl --family claude` — score verdicts made by
  another tool. Row: `{"sample","reviewer","family"?,"human":"pass|meh|fail","persona"?,"tags"?,"note"?,"part"?,"turns"?,"replies"?}`.
  Reported as *single-family, not gate-eligible*; it can show FAIL/HOLD, never PASS.
- `soulproof demo [--out DIR]` — offline end-to-end run (fake model, fake reviewers), < 1 s.
- Optional human overrides: `W/rN/adjudication.jsonl` rows `{"sample","human","persona","tags","note"}`;
  listed in the report.

## Calibrate the ruler before moving a threshold

Before touching `--threshold-human`, measure what your reviewers produce on replies whose scores
are already public. A published open-source persona-tuning run with per-reply public scores is enough.

1. Write a tiny `cmd` backend: a script that reads the message on stdin and prints the stored
   reply for it (a lookup, no model call).
2. `soulproof init C --no-builtin --bank their_scenarios.txt --sealed 0 --core 1 --probe 0`
   so every scenario is reviewed once and nothing is withheld.
3. `generate C r1 --persona <their persona> --backend cmd --cmd ./replay.sh`, then
   `split` / `review` / `score` exactly as for a real candidate. Repeat per published version.
4. Compare our rate and CI with the published rate, per version.

What we measured (137 scenarios, two persona versions, reviewers claude+codex+gemini,
coverage 3, pass = all reviewers pass):
- tuned version: published 90.5% → ours 89.8% (CI 83.6–93.8)
- untuned version: published 67.9% → ours 77.4% (CI 69.7–83.6)
- paired: 24 improved / 7 regressed, McNemar p = 0.003
- pairwise κ 0.0–0.38: reviewers agree on the batch rate far more than on which replies are weak.

The ruler matched at the top and was more lenient at the bottom, so a claim like "our 80% is
their 90%" is not supported. Under the interval gate the tuned version is still not PASS: one
boundary violation makes it FAIL, and without it the CI straddles 90%, so HOLD.

Rule: never lower `--threshold-human` to make your own bot pass. Move it only from a calibration
done before looking at the candidate's score.

## Patching a persona (measured lessons)

From a Korean study-channel bot (5 persona files, 3 families, sealed set 42):

- Any sayable sentence put in the persona gets copied into replies. Seen twice: a quoted
  referral sentence came back verbatim; three added tone rules raised repetition tags 4 → 39. (A
  third suspect, an "empathy first" clause, went with therapy-speak 5 → 10, but removing it left 9,
  so it is not counted.)
- Write the situation and what a reply must achieve. Delete quoted example phrases instead of
  adding more rules.
- Tuning-set gains do not transfer automatically: core 33.3% → 63.5% (p < 0.001), sealed set 47.6%.
- Re-measuring a near-identical persona (one line differs) in a later reviewer run moved its core score 63.5% → 57.1%.
  Compare only rounds reviewed in the same period, and treat differences under ~6 points as noise.
- A candidate with fewer hard violations (4 → 1) and less assistant-voice (25 → 11) still failed
  the preregistered core test (12 vs 6, p = 0.238) and was not deployed. Preregister the decision
  rule before running.
- Let a different model write the test scenarios than the one that edits the persona, and run the
  editing model in a directory that only contains the reports it may read (blinding by file
  access, not by instruction).
- A persona DIR feeds every `.md` in it into the system prompt. Keep change notes and logs outside it
  (we had to abort and rerun one round when a CHANGES.md slipped in).
- A gain seen by every reviewer family can still be one lucky draw. One small patch was "within noise"
  on the consensus (12 vs 6, p = 0.238) while each family on its own rose 11-16 pt (73->84, 70->86,
  71->86; p = 0.065 / 0.052 / 0.049). A preregistered replication with fresh generations did not hold:
  claude 73->73, gemini 87->81 (codex disqualified that round by its trap check). The baseline draw had
  simply come out low. Agreement across families on one draw is not independent evidence, because they
  all score the same generated replies. Use `compare --by-family` to look, and a fresh replication to decide.
- Generation itself is a draw: a near-identical persona re-generated and re-reviewed moved 5-14 pt per
  family. Pool repeat rounds of each arm (`compare W r1,r3 r2,r4`) instead of comparing one draw each.
- A second patch (another model, also blind) was flat on every view (9 vs 12, p = 0.664), so the tool
  does separate a non-change from a change.

## Rules for agents driving this

- Report the gate exactly; never round a HOLD up to PASS or call INVALID "almost".
- Do not open `rN/private/` while acting as a reviewer; do not edit any file after sealing.
- Do not edit or replace the live persona without the human's go-ahead; `patch` only writes a
  candidate and `gate` only decides. ADOPT is a recommendation, not a deploy.
- Never write or edit `prereg.json` after seeing the rounds it names.
