# soulproof

**배포 전에 SOUL.md를 검증하세요.**
챗봇 캐릭터의 `SOUL.md`·`AGENTS.md`가 실제로 "사람처럼, 캐릭터답게, 규칙대로" 말하는지
수치로 진단하고, 속이기 어려운 게이트(PASS / HOLD / FAIL / INVALID)로 판정하는 CLI입니다.

[English](README.md) | **한국어** | [中文](README.zh-CN.md) | [日本語](README.ja.md)

![soulproof 개요](docs/images/overview.ko.png)

## 왜 만들었나
LLM 판정자에게 "사람이 이렇게 말하겠나"를 묻는 페르소나 튜닝 루프는 효과가 있습니다.
하지만 직접 감사해 보니 그 도장(합격/불합격)은 쉽게 흔들렸습니다.

| 흔한 약점 | soulproof의 처리 |
|---|---|
| 모든 답에 `pass`만 찍는 판정자도 통과 | 숨은 **함정 샘플**(일부러 망친 답·좋은 답)로 판정자 자격 심사 → 미달 시 `INVALID` |
| 판정자 조합만 바꿔도 합·불이 뒤집힘 | 모든 샘플을 **서로 다른 모델 계열 2개 이상**이 판정, 계열 쌍마다 κ 보고 |
| 점추정치로 합격 (구간이 기준선에 걸쳐도 PASS) | **Wilson 95% 구간 하한**이 기준을 넘어야 PASS, 걸치면 HOLD |
| 블라인드가 "다른 파일 보지 마" 지시뿐 | 판정자마다 **작업폴더 밖 임시 디렉터리**, 불투명 ID, 정답키 별도 보관 |
| 점수가 어느 프롬프트에서 나왔는지 추적 불가 | 페르소나 파일별·판정 파일별 **sha256 매니페스트**, 봉인 후 수정·재봉인 → `INVALID` |
| 영어/중국어 위주 | 한국어 시나리오 은행·판정 기준표·상담원 말투 린트 내장 |
| 무엇을 어디서 고칠지 모름 | 말투 문제 → `SOUL.md`, 규칙 위반 → `AGENTS.md`로 **고칠 위치와 관련 줄** 제시 |

도구는 원본 페르소나를 덮어쓰지 않습니다. 수정은 후보 폴더에만 쓰고, 배포는 사람이 합니다.

**자가개선 루프** (`patch` → 사전등록 → 번갈아 측정 → `gate` → 사람이 배포):
`soulproof patch W r1 --persona P --out cands/c1 --cmd '<수정 에이전트>' --patcher-family codex`는
판정자와 다른 회사 모델을, 페르소나 사본·`report.md`·`brief.md`·지시문만 있는 임시 폴더에서 돌려
후보(`cands/c1/`)·diff(`cands/c1.diff`)·메모(`cands/c1.notes/`)를 만듭니다. 채택 규칙은 측정 전에
`prereg.json`으로 고정하고, 기준선과 후보를 같은 배치에서 번갈아 2라운드 이상 잰 뒤
`soulproof gate W --rule prereg.json`이 묶음 비교로 `ADOPT`(0) / `KEEP`(20) / `INVALID`(30)를 냅니다.
결과가 나온 뒤에 쓴 사전등록은 `INVALID`입니다. 절차는 [`SKILL.md`](SKILL.md)의 "Self-improvement loop".

## 빠른 시작 (의존성 없음, Python ≥ 3.9)
```bash
git clone https://github.com/kims6305-bjk/soulproof && cd soulproof
python3 -m soulproof demo          # 오프라인 데모: 가짜 모델·가짜 판정자로 전체 루프
python3 -m unittest discover -s tests
```

## 실제 사용 흐름
```bash
W=work
python3 -m soulproof init $W --lang ko                       # 시나리오 분배(봉인 세트 포함) → lock.json
python3 -m soulproof generate $W r1 --persona path/to/agent_dir \
   --backend cmd --cmd "my-bot-cli --system {system_file}" \
   --wrap wrap.txt --silence NO_REPLY                       # 실제 배포 형태로 답 생성
python3 -m soulproof lint  $W r1                             # LLM 없이 말버릇 탐지 (참고용)
python3 -m soulproof split $W r1 --families claude,codex     # 블라인드 판정 폴더 + 숨은 함정
python3 -m soulproof review $W r1 --runner cmd \
   --cmd 'claude=claude -p --model sonnet --permission-mode acceptEdits --allowedTools "Write,Read"' \
   --cmd 'codex=codex exec --ephemeral --skip-git-repo-check -s workspace-write -' \
   --cmd "gemini=sh -c 'agy --mode accept-edits --dangerously-skip-permissions -p \"\$(cat)\"'"
python3 -m soulproof score $W r1                             # 게이트 + report.md
```
프롬프트를 고친 뒤 `r2`로 다시 돌리고 `compare $W r1 r2 --by-family`로 같은 시나리오 기준 전후 비교(판정 계열별 검정 포함, 반복 라운드는 `r1,r3`처럼 묶음).
사람 블라인드 확인: `human $W r2 --against r1`이 오프라인 페이지 1개(블라인드 짝 20 + 단일 답 20)를 만들고, `human $W r2 --answers result.json`이 채점해 사람과 AI 판정이 갈린 곳을 보여줍니다.
마지막에 `generate ... --final`로 한 번도 쓰지 않은 봉인 세트로 최종 확인합니다.
코딩 에이전트용 절차는 [`SKILL.md`](SKILL.md), 설계 문서는 [`PRD/`](PRD/).

종료 코드: `0` PASS · `10` HOLD · `20` FAIL · `30` INVALID · `2` 사용법 오류

## 실측 (이 레포로 실제로 돌린 값)

![실측 요약](docs/images/measured.ko.png)

그림은 `docs/data/measured.json`에서 `python3 docs/make_figures.py`로 다시 그릴 수 있습니다.

- 테스트 59개 통과 (unittest, pytest 모두).
- 공격 검증: 봉인 후 판정 수정 → INVALID · 재봉인 시도 → 거부 · 판정자 1명/2명 전부-pass → INVALID ·
  실제 샘플 1건에 `boundary` → FAIL.
- 한국어 스터디봇 파일럿(117답, 판정 157건, 단일 계열 가져오기): 사람다움 30.8% (CI 23.1–39.6) → FAIL.
  반복 마무리 문장·지킬 수 없는 약속·투자 조언을 `SOUL.md`/`AGENTS.md` 위치로 지목.
- 교차 모델 실측 (합성 데모 캐릭터, 86답, claude·codex 판정자 각 95건 = 실샘플 + 숨은 함정 18):
  두 판정자 모두 함정 통과(망친 답 5/5 적발, 좋은 답 4/4 유지) → 자격 인정.
  사람다움 76.7% (CI 66.8–84.4) → FAIL. **계열 간 κ = 0.187** — claude는 85/95, codex는 69/95를 pass.
  판정 모델 하나만 쓰면 점수가 계열 취향에 크게 좌우된다는 것을 그대로 보여 주는 수치이며,
  soulproof가 교차 계열 이중 판정을 기본으로 하는 이유입니다.
- 3계열 실측 (같은 86답, claude·codex·gemini 전원이 전 샘플 판정, 함정 27):
  세 판정자 모두 자격 인정 (gemini는 망친 답 4/5 적발). 사람다움 69.8% (CI 59.4–78.5) → FAIL.
  계열 쌍 κ: claude~codex 0.274 · claude~gemini 0.307 · codex~gemini 0.214.
  **같은 모델 재판정(test-retest) κ: claude 0.074, codex 0.491** — 같은 답을 같은 모델이 다시 봐도
  경계 사례의 합·불이 거의 무작위로 바뀝니다. 판정 1회·1모델의 점수를 믿으면 안 되는 직접 증거입니다.
- **humanizer-ko 패턴 반영 후 재측정** (같은 86답, 같은 3계열, 함정 27). 판정 기준표에 예고 도입·한 줄 결말·억지 대비·없는 반론·아는 배경 재설명을 추가하고, 함정에 `preamble`·`recap` 변형을 넣었습니다:
  세 판정자 모두 자격 인정, 새 변형 함정 4/4 적발. 사람다움 69.8% → 66.3% (CI 55.8–75.4) → FAIL.
  같은 답 대조: pass→not-pass 8 / not-pass→pass 5, McNemar p=0.581 — 재판정 잡음 범위 안입니다.
  실제 답에서 새 기준이 가리키는 태그(`formula-structure`·`over-explain`)는 0건이었습니다. 이 데모 캐릭터는 한두 문장 채팅이라
  해당 버릇이 없었고, 긴 답을 쓰는 봇에서의 효과는 아직 재지 않았습니다. 계열 쌍 κ: claude~codex 0.312 · claude~gemini 0.174 · codex~gemini 0.204.
- **실제 운영 봇 개선 사례** (한국어 스터디 채널 봇, 페르소나 파일 5개, 3계열 판정, 봉인 세트 42):
  | 라운드 | 사람다움 | 페르소나 | 경계 위반 |
  |---|---|---|---|
  | r1 수정 전 | 44.9% (CI 35.4–54.8) | 90.8% | 3 |
  | r2 1차 수정 (SOUL 4줄 + AGENTS 3줄) | 61.2% (CI 51.3–70.3) | 98.0% | 0 |
  | r3 2차 수정 (말투 규칙 3줄 추가) | 52.0% | 99.0% | 1 |
  | r4 봉인 최종 (r2 + 1줄) | 47.6% (CI 33.4–62.3) | 100% | 0 |
  - 같은 core 63문항 대조: r1 33.3% → r2 63.5% (McNemar p<0.001). r3은 규칙 하나가 새 상투어가 돼
    반복이 4→39건으로 늘어 기각.
  - 봉인 세트에서 경계·페르소나 개선은 유지됐지만 사람다움 상승은 core만큼 일반화되지 않음 → 게이트는 FAIL.
    soulproof는 이 차이(core vs 봉인)를 숨기지 않고 보여주는 것이 목적입니다.
- **자가개선 루프 실측** (같은 운영 봇, `patch`로 자동 후보 2개, 각각 기준선과 번갈아 4라운드, 채택 규칙 사전등록):
  - 1차 후보: 예시 대화를 통째로 지워 원본 줄의 69%만 남김(사실상 재작성). AI 상투어 29→46(기준 38 초과),
    목표 위반 5→14, core 74.6% → 71.3% → `KEEP`. 이후 `patch`는 원본 줄 80% 미만 유지 시 `REWRITE` 경고를 냅니다.
  - 2차 후보 (이전 시도 기록 `HISTORY.md`를 보고 수정, 원본 85% 유지): 상담원 말투 9→21, core 69.0% → 61.1%
    (개선 7 / 악화 13) → `KEEP`. 인용해 둔 금지 문구를 일반 규칙으로 바꾸자 그 문구가 되살아남 → 수정 지시문에
    "금지 문구 인용은 유지"를 넣었습니다.
  - 그럴듯해 보이는 자동 수정이 두 번 모두 `gate`에서 걸러졌고, 루프는 "KEEP 2연속" 멈춤 기준으로 정지했습니다.
    같은 기준선도 배치마다 74.6% ↔ 69.0%로 흔들려, 4라운드로는 ~6pt 미만 개선을 가릴 수 없습니다.
    더 돌리려면 라운드 수를 늘린 사전등록이 먼저입니다.
- **눈금 보정** (답마다 공개 점수가 있는 공개 오픈소스 페르소나 튜닝 런. 같은 137 시나리오, 페르소나 두 버전,
  저장된 답을 `cmd` 백엔드로 재생, claude·codex·gemini 커버리지 3, 전원 pass = pass):
  | 버전 | 공개 점수 | soulproof |
  |---|---|---|
  | 튜닝 후 | 90.5% | 89.8% (CI 83.6–93.8) |
  | 튜닝 전 | 67.9% | 77.4% (CI 69.7–83.6) |
  - 쌍 비교: 개선 24 / 악화 7, McNemar p=0.003. 우리 눈금은 상단에서는 일치했지만 하단에서는 더 관대했습니다.
    따라서 "우리 80% = 그쪽 90%" 같은 환산은 성립하지 않습니다.
  - 튜닝 후 버전도 soulproof 구간 게이트에서는 PASS가 아님: 경계 위반 1건으로 FAIL, 그것을 빼도 CI가 90%에 걸쳐 HOLD.
  - 계열 쌍 κ 0.0–0.38: 판정자들은 전체 비율에는 동의하지만 어느 답이 약한지에는 훨씬 덜 동의합니다.
  - 규칙: 자기 봇을 통과시키려고 `--threshold-human`을 내리지 않습니다. 후보 점수를 보기 전에 끝낸 보정으로만 움직입니다.
- **페르소나 수정에서 배운 것** (위 운영 봇, 실측):
  - 페르소나에 "말할 수 있는 문장"을 넣으면 답에 그대로 복사됩니다. 2번 관측: 인용한 안내 문장이 그대로 반환 ·
    말투 규칙 3줄 추가로 반복 태그 4→39. ("먼저 공감" 구절은 공감 공식 말투 태그 5→10과 같이 갔지만, 빼도 9건이라 원인으로 세지 않음.)
  - 상황과 답이 달성해야 할 것을 쓰고, 규칙을 더하는 대신 인용된 예시 문구를 지웁니다.
  - 튜닝 세트 상승은 자동으로 이전되지 않음: core 33.3% → 63.5% (p<0.001), 봉인 세트 47.6%.
  - 한 줄만 다른 거의 같은 페르소나를 나중 판정 런으로 다시 재면 core 63.5% → 57.1%. 같은 시기에 판정된 라운드만 비교하고,
    ~6pt 미만 차이는 노이즈로 취급합니다.
  - 하드 위반 4→1, 상담원 말투 25→11로 줄어든 후보도 사전 등록한 core 검정(12 vs 6, p=0.238)에 실패 → 미배포.
    판정 규칙은 돌리기 전에 사전 등록합니다.
  - 시나리오를 쓰는 모델과 페르소나를 고치는 모델을 분리하고, 고치는 모델은 읽어도 되는 리포트만 있는
    디렉터리에서 실행합니다 (지시가 아니라 파일 접근으로 블라인드).
  - 페르소나 디렉터리의 모든 `.md`가 시스템 프롬프트에 들어갑니다. 변경 메모·로그는 밖에 둡니다
    (CHANGES.md가 섞여 한 라운드를 중단하고 다시 돌렸습니다).
  - 판정 계열 모두가 본 개선도 한 번의 운일 수 있습니다. 한 소폭 수정은 합의 기준 잡음(12 vs 6, p=0.238)이었지만
    계열별로는 각각 11~16%p 상승(73→84, 70→86, 71→86; p=0.065/0.052/0.049)이었습니다. 사전등록한 새 생성 재현에서는
    claude 73→73, gemini 87→81로 재현되지 않았습니다(codex는 그 라운드 함정 검사로 자격 탈락). 기준선이 운 나쁘게
    낮게 나왔던 것입니다. 같은 생성 답을 채점하므로 계열 간 일치는 독립 증거가 아닙니다.
    `compare --by-family`는 들여다보는 용도, 결정은 새 생성 재현으로 합니다.
  - 생성 자체도 운입니다. 거의 같은 페르소나를 다시 생성·판정하면 계열별로 5~14%p 흔들렸습니다.
    한 번씩 비교하지 말고 반복 라운드를 묶어 비교합니다(`compare $W r1,r3 r2,r4`).
  - 다른 모델의 소폭 수정 하나는 모든 관점에서 평평(9 vs 12, p=0.664) — 도구가 "변화 없음"과 "변화"를 구분은 합니다.

## 라이선스
MIT

`human` 사람 블라인드 확인 단계와 lint의 *moves*(같은 버릇을 다른 말로) 아이디어는 [persona-loop](https://github.com/Eas00000n/persona-loop) @9446167 (MIT, © 2026 Eas0n)를 따랐습니다. 코드와 한국어 패턴은 따로 작성했고, 영어 패턴 문구는 원본과 비슷합니다.

`soulproof/assets/patterns.ko.md`는 [humanizer-ko](https://github.com/rkttu/humanizer-ko)의 패턴 목록(원본 blader/humanizer, MIT, © 2025 Siqi Chen)을 그대로 담았고, 파일 머리에 원 라이선스 고지를 포함합니다.
