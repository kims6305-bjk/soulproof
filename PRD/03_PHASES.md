# Phases

## Phase 1 — v0.1 (this build)
- [ ] R1–R3 scenarios + lock, Korean & English banks
- [ ] R4–R8 generation (openai, anthropic, cmd, fake)
- [ ] R9 lint with ko/en language packs
- [ ] R10–R14 blind split, cross-family assignment, traps, qualification, cmd runner
- [ ] R15–R18 consensus, Wilson gate (PASS/HOLD/FAIL/INVALID), hard violations, holdout gap
- [ ] R19–R20 manifest custody
- [ ] R21–R22 report + compare
- [ ] R23–R24 packaging, SKILL.md, offline demo
Done = acceptance criteria 1–6 in 01_PRD.md, evidence in `VERIFICATION.md`.

## Phase 2
- Local-model reviewer family (ollama / llama.cpp) for a third, offline family.
- Optional "suggest patch" report section (still human-applied).
- Domain axes pack for expert bots (accuracy + citation) plugged in as extra verdict fields.

## Phase 3
- CI action: run lint + score on PRs that touch a persona file.
