# Project spec — rules for whoever writes the code

## Must
- Python ≥ 3.9 standard library only (no f-string backslash-in-braces; 3.9 compatible).
- Package `persona_gate/` (modules by concern: scenarios, generate, lint, review, score, custody,
  report, cli, langpacks). `python -m persona_gate` and `pgate` entry point via pyproject.
- Deterministic given `--seed`. All randomness through one seeded `random.Random`.
- Tests with stdlib `unittest` (runnable by pytest too) in `tests/`. Each R-ID group has a test
  whose name contains the ID (e.g. `test_R13_rubber_stamp_disqualified`).
- Every refusal prints what to do next (exact flag or file).
- Exit codes: 0 PASS, 10 HOLD, 20 FAIL, 30 INVALID, 2 usage error.

## Must not
- Read or copy any third-party persona-loop source. Work from this PRD only.
  (Exception, later: `human.py` and lint *moves* were added after reading persona-loop @9446167, MIT; credited in README.)
- Write API keys, prompts of real bots, or real user messages into the repo.
- Make network calls in tests. Use the `fake` backend / fake reviewers.
- Auto-edit the user's persona file.

## Language packs (`persona_gate/langpacks/{ko,en}.json`)
Fields: `turn_labels` (user/bot), `stock_openers`, `stock_closers`, `as_an_ai` phrases,
`promise_templates` (for traps), `markdown_injection` sample, `known_good` replies (≥ 30),
`writing_system` regex, `rubric` path, `bank` path.

## Rubric (`persona_gate/assets/rubric.<lang>.md`)
Original text. Defines `human` (pass / meh / fail), `persona` (pass / fail), the closed tag list,
the rule that a pattern repeated across > 1/8 of a batch caps those replies at `meh`, and
"judge silence as a choice".
