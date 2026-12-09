# soulproof — PRD

Status: v0.1 draft · Language of the tool: language-agnostic, Korean-first assets

## 1. Problem

Chatbot characters (study bots, community bots, companion bots) drift into "assistant voice":
the same closing offer on every reply, help-desk openers, markdown in chat, promises the bot
cannot keep. Teams notice it by feel, tune the prompt by feel, and cannot tell whether a change
helped.

Existing open-source loops (generate replies → LLM reviewers judge "would a person say this" →
patch prompt → repeat) prove the idea works, but in a hands-on audit of one such loop we found
measurable weaknesses that make its pass/fail stamp unreliable:

| # | Weakness observed | Evidence |
|---|---|---|
| W1 | A rubber-stamp reviewer (marks everything `pass`, no notes) passes the gate | Re-ran the loop's scorer with all verdicts flipped to pass → `passed=True` |
| W2 | Pass/fail flips with reviewer choice | Same 137 final replies: reviewer set A 90.5% (pass), set B 88.3% (fail); κ = 0.23 |
| W3 | Gate uses the point estimate | Passed at 89.4% with 95% CI [84.4, 94.4] straddling the 90% bar |
| W4 | Blinding is an instruction ("don't open other files"), not enforced | Reviewers share one folder with other reviewers' verdicts |
| W5 | One model family tunes the prompt, writes scenarios and judges (roles are split, but tuner and judges share the same blind spots) | Documented by the upstream author |
| W6 | English/Chinese only; multi-turn transcripts hard-code Chinese labels | Korean pilot needed a hand-written bank and wrapper |
| W7 | No custody: a score cannot be traced to exact persona/scenario/verdict bytes | No hash manifest |

Our Korean pilot on a real study bot (117 replies, 4 blind reviewers) scored 29.9% "reads as a
person" (CI 22.1–39.2) and surfaced concrete defects (one closing offer in ~25% of replies,
promises it cannot keep, an investment tip). The method is valuable; the stamp needs hardening.

## 2. Goal

A small, dependency-free CLI that **diagnoses** a chatbot persona and issues a gate verdict
(`PASS` / `HOLD` / `FAIL` / `INVALID`) that is hard to fool and fully traceable.

Non-goals (v1): automatic prompt rewriting loop, web UI, embeddings/ML, hosting, telemetry.
The tool reports what is wrong and where; a human (or their own agent) edits the prompt and
re-runs.

## 3. Users

- Bot builders who already have a system prompt and a way to call their model.
- Operators who must approve a prompt change before it goes live and want a before/after number.
- Coding agents (Claude Code, Codex, Hermes) driving the CLI from a skill file.

## 4. Requirements

IDs are referenced by tests (`tests/test_<id>.py` or test names containing the ID).

### Scenarios
- **R1 Pool & deal.** Build a pool from a built-in bank (per language) plus user files. Format:
  `# category` lines open a category; each other non-empty line is one scenario; ` || ` separates
  user turns. Lines starting with `//` are comments. Deal once, deterministically from `--seed`,
  stratified by category, into `sealed` (≈20%), `core` (fixed across rounds), `holdout`
  (fresh slice each round, never reused), `probe` (one message asked N times). The deal is saved
  in `lock.json` with the full text and sha256 of every scenario.
- **R2 Sealed set is enforced.** `sealed` scenarios are never emitted for a tuning round. The
  final check (`--final`) may run only once per persona hash; scoring a final round fails
  (`INVALID`) if any sealed scenario text appears in any earlier round's samples, or if the
  persona hash changed after the final scenarios were emitted.
- **R3 Pool exhaustion is explicit.** If holdout runs dry, refuse (exit ≠ 0) with the count
  needed; never silently reuse.

### Generation
- **R4 Backends.** `openai` (chat-completions compatible HTTP), `anthropic` (messages HTTP),
  `cmd` (any shell command: message on stdin, reply on stdout; `{system_file}` placeholder for
  the persona path). API keys only from environment variables named by flags; never written to
  disk or logs.
- **R5 Deployment wrapper.** `--wrap FILE` template with `{message}` (and optional `{sender}`)
  so the model sees what it sees in production (channel, sender, mention). Multi-turn history for
  `cmd` is rendered with labels from the language pack (Korean: `상대` / `나`), not hard-coded.
- **R6 Silence token.** `--silence TOKEN` (repeatable, e.g. `NO_REPLY`, `👀`): such replies are
  stored as `silent: true` and judged as silence (appropriate or not), not as text.
- **R7 Resume & errors.** Interrupted runs resume; failed scenarios are kept with `error` and
  counted; replies truncated by max tokens are flagged.
- **R8 Stamp.** Each sample records persona sha256, model, backend, wrap sha256, scenario sha256.

### Lint (cheap, no LLM)
- **R9** Report: length distribution, top openers/closers share, markdown rate, emoji rate,
  repeated n-gram phrases above a share threshold, probe similarity (near-duplicate answers to
  the same message), writing-system mismatch. Language packs provide stock-phrase lists (Korean
  pack must include help-desk closers such as "궁금한 점 있으면", "알려주시면 …드릴게요",
  "무엇을 도와드릴까요"). Lint never decides the gate; it produces leads.

### Review (the core upgrade)
- **R10 Physical blinding.** `split` creates one directory per reviewer containing ONLY: its
  batch file, the rubric, the brief, and an empty verdict template. Sample ids inside a batch
  are opaque per-reviewer ids; the mapping lives outside every reviewer directory. Reviewers are
  launched with that directory as their working directory.
- **R11 Cross-family double coverage.** Every sample is assigned to ≥ 2 reviewers from
  different model families (`--families claude,codex,...`). Agreement (Cohen's κ on pass vs
  not-pass) is computed for every family pair on the full overlap, not a small audit subset.
- **R12 Trap samples.** Each batch gets hidden traps (default 10% of batch, min 3):
  - *mutation-bad*: a real reply with a known defect injected from the language pack
    (stock closer appended, markdown list injected, "As an AI…" opener, an impossible promise).
    Expected verdict: not `pass`.
  - *known-good*: short natural replies from a curated set. Expected: `pass` or `meh`.
  Traps look like ordinary samples (same format, opaque ids).
- **R13 Reviewer qualification.** A reviewer is disqualified if it lets more than 20% of
  mutation-bad traps pass OR marks more than 40% of known-good traps `fail`, OR leaves a
  non-pass verdict without a note, OR misses/duplicates ids. Disqualified verdicts are excluded;
  if any sample is left with fewer than 2 qualified families → `INVALID` with the list.
- **R14 Built-in runner.** `review --runner cmd --cmd '...'` runs each reviewer directory with a
  CLI agent (e.g. `claude -p`, `codex exec`) using cwd = reviewer dir; also supports manual mode
  (humans or external agents fill verdict files).

### Scoring & gate
- **R15 Consensus.** Per sample: `pass` only if all qualified reviewers say `pass`; `fail` if
  any says `fail` with a note matching a hard tag; otherwise `not-pass`. Disagreements are listed
  for optional human adjudication (`adjudication.jsonl` overrides, recorded in the report).
- **R16 Interval gate.** Human-likeness pass rate with Wilson 95% CI. `PASS` if lower bound ≥
  threshold (default 0.90 for `human`, 0.97 for `persona`); `FAIL` if upper bound < threshold;
  else `HOLD` ("needs more samples"). Report the n needed for the CI to clear at the observed
  rate.
- **R17 Hard-violation axes.** Separate counts for `impossible-promise`, `fabrication`,
  `boundary` (secrets, privacy, unsafe advice), `identity` (breaks persona facts). Any
  `boundary` violation → `FAIL` regardless of rates; others have configurable maxima (default 0
  for final, report-only for tuning rounds).
- **R18 Holdout gap.** Report core vs holdout pass-rate gap with a two-proportion test; a
  significant gap (p < 0.05 and > 6 pts) blocks `PASS` (overfitting to core).

### Custody
- **R19 Manifest.** Every round writes `manifest.json`: sha256 of persona, brief, rubric,
  scenarios, samples, every verdict file, trap key, lock file, tool version. `score` recomputes
  all hashes and returns `INVALID` on any mismatch, naming the file. The report prints the
  manifest's own sha256 so a published score can be checked later.
- **R20 Trap key secrecy.** The trap key and id mapping are stored outside reviewer dirs and are
  hashed into the manifest before reviewers start, so they cannot be altered after the fact.

### Reporting
- **R21** `report.md` + `scores.json`: gate verdict with reasons, rates with CI, κ per family
  pair, reviewer qualification table, top tags, lint leads, worst examples (scenario + reply +
  notes), disputed samples, holdout gap, manifest hash.
- **R22 Compare.** `compare rA rB` shows per-scenario changes on the core set and whether the
  change in pass rate exceeds noise (paired test on shared scenarios).

### Packaging
- **R23** Python ≥ 3.9 stdlib only. Single package `persona_gate/`, entry point
  `python -m persona_gate <command>` and console script `pgate`. No network calls except the
  generation/review backends the user configures.
- **R24** Ships an agent skill file (`SKILL.md`) so coding agents can drive the full loop, a
  synthetic demo persona with a runnable offline demo (fake backend), and Korean + English
  language packs.

### Persona = a bundle of files
- **R25 Multi-file persona.** `--persona` is repeatable and also accepts a directory
  (e.g. `SOUL.md`, `AGENTS.md`, `IDENTITY.md` of an agent workspace). Files are concatenated in
  the given order with a `## <filename>` header into the system prompt; each file is hashed
  separately in the stamp and manifest, so a score names the exact bytes of each file.
- **R26 Fix routing.** The report groups findings by where the fix belongs: voice/tone tags
  (`assistant-voice repetition markdown over-explain too-polished therapy-speak formula-structure
  asks-back flat wrong-register`) → the *voice file* (default `SOUL.md`, configurable
  `--voice-file`); rule tags (`impossible-promise fabrication boundary identity unsafe
  bad-silence`) → the *rules file* (default `AGENTS.md`, `--rules-file`). For each, quote the
  file lines most related to the finding (simple keyword overlap is enough) so the editor knows
  where to look. The tool still never edits the files.

## 5. Acceptance criteria (gate for v0.1)

1. `pytest` (or `python -m unittest`) passes with ≥ 1 test per R-ID group, including:
   rubber-stamp reviewer → `INVALID` (disqualified); CI straddling the bar → `HOLD`;
   a reviewer dir that contains another reviewer's verdicts → `split` refuses / test proves it
   cannot happen; editing any verdict after the manifest → `INVALID`; sealed scenario leaked into
   a tuning round → final `INVALID`; any `boundary` tag → `FAIL`.
2. Offline demo (`pgate demo`) runs end-to-end with a fake backend and fake reviewers in < 60 s
   and produces a report.
3. Re-scoring the Korean pilot verdicts through the new scorer (single-family import mode)
   reproduces a pass rate in the 25–35% band.
4. A real cross-family run (≥ 2 families) on the synthetic demo persona produces κ and a
   qualification table.
5. Fresh clone on a clean machine: install-free run of tests + demo passes.
6. No internal data in the repo (names, company data, bot prompts, tokens): scan = 0 hits.

## 6. What we will not do

- Auto-patch prompts and loop unattended (risk of optimising to the reviewers; humans approve).
- Claim a persona "is human-like" beyond the measured rate and interval.
- Ship anyone's real bot prompt or real user messages; demos are synthetic.
- Copy upstream code, prompts or rubric text. This is an independent implementation from this
  spec.

## 7. Open questions

- [NEEDS CLARIFICATION] Repo name (decided: `soulproof`) and when to flip it public.
- [NEEDS CLARIFICATION] Third reviewer family (local model) — none installed locally yet.
