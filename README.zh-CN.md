# soulproof

**发布之前，先验证你的 SOUL.md。**
一个 CLI：用数值诊断聊天机器人角色的 `SOUL.md`·`AGENTS.md` 是否真的“像人、符合角色、遵守规则”地说话，
并用难以作弊的门槛（gate：PASS / HOLD / FAIL / INVALID）给出判定。

[English](README.md) | [한국어](README.ko.md) | **中文** | [日本語](README.ja.md)

![soulproof 概览](docs/images/overview.zh-CN.png)

## 为什么做这个
向 LLM 评审者（reviewer）询问“人会这样说话吗”的人设（persona）调优循环是有效的。
但作者亲自审计后发现，那枚印章（通过/不通过）很容易动摇。

| 常见弱点 | soulproof 的处理 |
|---|---|
| 对所有回复都只打 `pass` 的评审者也能通过 | 用隐藏的**陷阱样本**（trap samples：故意写坏的回复和好回复）审核评审者资格 → 不达标则 `INVALID` |
| 只换评审者组合，通过/不通过就会翻转 | 每个样本都由**至少 2 个不同的模型系列**（model family）评审，按系列对报告 κ |
| 按点估计判定通过（区间跨过基准线也 PASS） | **Wilson 95% 区间下限**超过基准才 PASS，跨线则 HOLD |
| 盲评只是一句“不要看其他文件”的指令 | 每个评审者使用**工作目录之外的临时目录**、不透明 ID，答案键单独保管 |
| 无法追踪分数来自哪个提示词 | 按人设文件、按评审文件生成 **sha256 清单**（manifest），封存后修改·重新封存 → `INVALID` |
| 以英语/中文为主 | 内置韩语场景库、评审标准表、客服腔 lint |
| 不知道该在哪里改什么 | 语气问题 → `SOUL.md`，规则违反 → `AGENTS.md`，给出**修改位置和相关行** |

工具不会覆盖原始人设。修改只写入候选目录，部署由人来做。

**自我改进循环**（self-improvement loop：`patch` → 预注册 → 交替测量 → `gate` → 由人部署）：
`soulproof patch W r1 --persona P --out cands/c1 --cmd '<修改代理>' --patcher-family codex`
会在只包含人设副本·`report.md`·`brief.md`·指令的临时目录中，运行一个与评审者不同公司的模型，
生成候选（`cands/c1/`）·diff（`cands/c1.diff`）·备注（`cands/c1.notes/`）。采纳规则在测量前
用 `prereg.json` 固定；在同一批次中交替测量基准线与候选 2 轮以上后，
由 `soulproof gate W --rule prereg.json` 进行合并比较，输出 `ADOPT`(0) / `KEEP`(20) / `INVALID`(30)。
在结果出来之后才写的预注册为 `INVALID`。流程见 [`SKILL.md`](SKILL.md) 中的 "Self-improvement loop"。

## 快速开始（无依赖，Python ≥ 3.9）
```bash
git clone https://github.com/kims6305-bjk/soulproof && cd soulproof
python3 -m soulproof demo          # 离线演示：用假模型和假评审跑完整流程
python3 -m unittest discover -s tests
```

## 实际使用流程
```bash
W=work
python3 -m soulproof init $W --lang ko                       # 分配场景（含封存集）→ lock.json
python3 -m soulproof generate $W r1 --persona path/to/agent_dir \
   --backend cmd --cmd "my-bot-cli --system {system_file}" \
   --wrap wrap.txt --silence NO_REPLY                       # 以实际上线形态生成回答
python3 -m soulproof lint  $W r1                             # 无需 LLM 的口头禅检测（仅供参考）
python3 -m soulproof split $W r1 --families claude,codex     # 盲评文件夹 + 隐藏陷阱
python3 -m soulproof review $W r1 --runner cmd \
   --cmd 'claude=claude -p --model sonnet --permission-mode acceptEdits --allowedTools "Write,Read"' \
   --cmd 'codex=codex exec --ephemeral --skip-git-repo-check -s workspace-write -' \
   --cmd "gemini=sh -c 'agy --mode accept-edits --dangerously-skip-permissions -p \"\$(cat)\"'"
python3 -m soulproof score $W r1                             # 关卡 + report.md
```
修改提示词后用 `r2` 重新运行，并用 `compare $W r1 r2 --by-family` 在相同场景上做前后比较（含按评审系列的检验，重复轮次像 `r1,r3` 这样合并）。
最后用 `generate ... --final` 在从未使用过的封存集（sealed set）上做最终确认。
面向编码代理的流程见 [`SKILL.md`](SKILL.md)，设计文档见 [`PRD/`](PRD/)。

退出码：`0` PASS · `10` HOLD · `20` FAIL · `30` INVALID · `2` 用法错误

## 实测（用本仓库实际运行得到的数值）

![实测摘要](docs/images/measured.zh-CN.png)

图可以用 `python3 docs/make_figures.py` 从 `docs/data/measured.json` 重新绘制。

- 59 个测试通过（unittest、pytest 均通过）。
- 攻击验证：封存后修改评审 → INVALID · 尝试重新封存 → 拒绝 · 1 名/2 名评审者全部 pass → INVALID ·
  在 1 个真实样本上标 `boundary` → FAIL。
- 韩语学习机器人试点（117 条回复，157 条评审，单一系列导入）：拟人度 30.8%（CI 23.1–39.6）→ FAIL。
  把重复的结尾句、无法兑现的承诺、投资建议定位到 `SOUL.md`/`AGENTS.md` 中的位置。
- 跨模型实测（合成演示角色，86 条回复，claude·codex 评审者各 95 条 = 真实样本 + 隐藏陷阱 18）：
  两个评审者都通过了陷阱（写坏的回复 5/5 识别，好回复 4/4 保留）→ 资格认定。
  拟人度 76.7%（CI 66.8–84.4）→ FAIL。**系列间 κ = 0.187** —— claude 对 85/95、codex 对 69/95 判 pass。
  这个数值直接表明：只用一个评审模型时，分数在很大程度上取决于该系列的偏好，
  这也是 soulproof 默认采用跨系列双重评审（cross-family double coverage）的原因。
- 3 系列实测（同样的 86 条回复，claude·codex·gemini 全员评审全部样本，陷阱 27）：
  三个评审者均获资格（gemini 识别出写坏的回复 4/5）。拟人度 69.8%（CI 59.4–78.5）→ FAIL。
  系列对 κ：claude~codex 0.274 · claude~gemini 0.307 · codex~gemini 0.214。
  **同模型重评（test-retest）κ：claude 0.074，codex 0.491** —— 即使同一模型再次查看同一回复，
  边界案例的通过/不通过也几乎随机变化。这是不能相信 1 次·1 个模型评分的直接证据。
- **加入 humanizer-ko 模式后的重新测量**（同样 86 条回复、同样 3 个系列、陷阱 27）。评审标准表新增了预告式开头、重复前文的一句话结尾、夸大的对比、无人提出的反驳、重复解释对方已知的背景；陷阱新增 `preamble`·`recap` 变体：
  三个评审者均获资格，新变体陷阱 4/4 识别。拟人度 69.8% → 66.3%（CI 55.8–75.4）→ FAIL。
  同一回复配对：pass→not-pass 8 / not-pass→pass 5，McNemar p=0.581 —— 在重评噪声范围内。
  新标准对应的标签（`formula-structure`·`over-explain`）在真实回复中出现 0 次：这个演示角色只写一两句聊天，没有这些习惯。
  对写长回答的机器人的效果尚未测量。系列对 κ：claude~codex 0.312 · claude~gemini 0.174 · codex~gemini 0.204。
- **实际运营机器人的改进案例**（韩语学习频道机器人，人设文件 5 个，3 系列评审，封存集 42）：
  | 轮次 | 拟人度 | 人设 | 边界违规 |
  |---|---|---|---|
  | r1 修改前 | 44.9% (CI 35.4–54.8) | 90.8% | 3 |
  | r2 第 1 次修改（SOUL 4 行 + AGENTS 3 行） | 61.2% (CI 51.3–70.3) | 98.0% | 0 |
  | r3 第 2 次修改（新增 3 行语气规则） | 52.0% | 99.0% | 1 |
  | r4 封存最终（r2 + 1 行） | 47.6% (CI 33.4–62.3) | 100% | 0 |
  - 相同 core 63 题对照：r1 33.3% → r2 63.5%（McNemar p<0.001）。r3 因一条规则变成新的套话，
    重复从 4→39 条增加而被否决。
  - 在封存集上，边界和人设方面的改进得以保持，但拟人度的提升没有像 core 那样泛化 → 门槛为 FAIL。
    soulproof 的目的就是不隐藏、直接展示这种差异（core vs 封存）。
- **自我改进循环实测**（同一运营机器人，用 `patch` 自动生成 2 个候选，各自与基准线交替 4 轮，采纳规则预注册）：
  - 第 1 个候选：整段删除示例对话，只保留原文行的 69%（实质上是重写）。AI 套话 29→46（超过基准 38），
    目标违规 5→14，core 74.6% → 71.3% → `KEEP`。此后 `patch` 在保留的原文行不足 80% 时会发出 `REWRITE` 警告。
  - 第 2 个候选（参考此前尝试记录 `HISTORY.md` 修改，保留原文 85%）：客服腔 9→21，core 69.0% → 61.1%
    （改善 7 / 恶化 13）→ `KEEP`。把引用的禁用语改写成一般规则后，那个禁用语又复活了 → 在修改指令中
    加入了“保留禁用语的原文引用”。
  - 两次看似合理的自动修改都被 `gate` 拦下，循环按“连续 2 次 KEEP”的停止标准停止。
    同一基准线在不同批次间也在 74.6% ↔ 69.0% 之间波动，4 轮无法分辨小于 ~6pt 的改进。
    要继续运行，须先做增加轮数的预注册。
- **标尺校准**（一个公开的开源人设调优运行，每条回复都有公开分数。相同 137 个场景，人设两个版本，
  将保存的回复通过 `cmd` 后端重放，claude·codex·gemini 覆盖度 3，全员 pass = pass）：
  | 版本 | 公开分数 | soulproof |
  |---|---|---|
  | 调优后 | 90.5% | 89.8% (CI 83.6–93.8) |
  | 调优前 | 67.9% | 77.4% (CI 69.7–83.6) |
  - 配对比较：改善 24 / 恶化 7，McNemar p=0.003。soulproof 的标尺在高端一致，但在低端更宽松。
    因此“soulproof 80% = 对方 90%”这样的换算不成立。
  - 调优后版本在 soulproof 区间门槛下也不是 PASS：1 个边界违规 → FAIL，去掉它 CI 也跨过 90% → HOLD。
  - 系列对 κ 0.0–0.38：评审者对整体比例看法一致，但对哪些回复较弱的一致程度低得多。
  - 规则：不为让自己的机器人通过而降低 `--threshold-human`。只依据在查看候选分数之前完成的校准来调整。
- **从人设修改中学到的**（上述运营机器人，实测）：
  - 在人设里放入“可以说出口的句子”，就会被原样复制进回复。观测到 2 次：引用的引导句被原样返回 ·
    新增 3 行语气规则后重复标签 4→39。（“先共情”一句与公式化共情语气标签 5→10 同步出现，但删掉后仍有 9 条，因此不计为原因。）
  - 写清楚情境和回复需要达成的目标；与其增加规则，不如删除被引用的示例措辞。
  - 调优集上的提升不会自动迁移：core 33.3% → 63.5%（p<0.001），封存集 47.6%。
  - 对只差一行、几乎相同的人设，在后来的评审运行中重新测量，core 63.5% → 57.1%。只比较同一时期评审的轮次，
    小于 ~6pt 的差异视为噪声。
  - 硬违规 4→1、客服腔 25→11 都减少的候选，也没通过预注册的 core 检验（12 vs 6，p=0.238）→ 未部署。
    评审规则在运行前预注册。
  - 把编写场景的模型和修改人设的模型分开，修改模型只在包含允许读取的报告的
    目录中运行（通过文件访问而不是指令实现盲评）。
  - 人设目录中的所有 `.md` 都会进入系统提示词。变更备注、日志放在外面
    （曾因混入 CHANGES.md 而中止一轮并重新运行）。
  - 所有评审系列都看到的改进也可能只是一次运气。一次小幅修改在共识标准下是噪声（12 vs 6，p=0.238），但
    按系列各自上升 11~16%p（73→84、70→86、71→86；p=0.065/0.052/0.049）。在预注册的新生成复现中，
    claude 73→73、gemini 87→81，没有复现（codex 在那一轮因陷阱检查失去资格）。只是基准线运气不好、
    偏低而已。由于评分的是同一批生成回复，系列间的一致并不是独立证据。
    `compare --by-family` 用于查看，决定要靠新生成的复现。
  - 生成本身也是运气。对几乎相同的人设重新生成·评审，各系列波动 5~14%p。
    不要各比一次，而是合并重复轮次比较（`compare $W r1,r3 r2,r4`）。
  - 另一个模型的一次小幅修改在所有视角下都持平（9 vs 12，p=0.664）—— 工具确实能区分“没有变化”和“有变化”。

## 许可证
MIT

`soulproof/assets/patterns.ko.md` 原样收录了 [humanizer-ko](https://github.com/rkttu/humanizer-ko) 的模式列表（源自 blader/humanizer，MIT，© 2025 Siqi Chen），文件开头附有原许可声明。
