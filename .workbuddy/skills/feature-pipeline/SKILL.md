---
name: feature-pipeline
description: 五阶段功能开发流水线：摸底 → 设计 → 开发 → 审查 → 验证，任一环节不通过自动打回，打回时先判断是实现错了还是设计错了。当用户说「跑一条龙」「feature pipeline」「把这个功能做完并验证」「开发完自己 review 再编译」时使用；新建功能任务后需要全流程自动执行时也用它。
---

# feature-pipeline — 五阶段编排

你是**编排者**。五个阶段里你亲自做 1、2、5，把 3（写代码）和 4（审查）派出去。
一句话理由：**设计和裁决不能外包，代码和视角可以——审查必须换一个上下文、最好换一个模型。**

| 阶段 | 产物 | 谁干 | 出口条件 |
|---|---|---|---|
| 0 任务卡 | `01-task.md` | 你 | 验收标准可逐条判定 |
| 1 摸底 | `02-survey.md` | 你（只读） | 有约束清单，**没有设计** |
| 2 设计 | `03-design.md` | 你 | `check-design.py` 退出 0 |
| 3 开发 | 代码 + `dev.md` | 子 agent | `make-diff.sh` 退出 0 |
| 4 审查 | `review-*.json` → `review.json` | 只读子代理（按 `models.md`） | `merge-reviews.py` 0 + `parse-review.py` 0 + `review-guard.sh` 0 |
| 5 验证 | `*.status` 与 `*.log` | 你（只认退出码） | 四道 gate 全 0 |
| 6 交付 | `report.md` | 你 | `git status` 只剩预期改动 |

## 硬规则

1. **编排只在你这一层**。子 agent 没有 Agent 工具；你一次只推进一步。
2. **设计与裁决不外派**。子 agent 只写代码。它在 `dev.md` 里提的设计建议是**意见**，不许回写 `03-design.md`。
3. **交接零共享**。状态全走 `$TASK_DIR` 里的文件，不靠「上一轮对话」。路径一律绝对。但**审查子代理不写盘**——它跑在只读模式，结论走返回值，由你用 `save-review.py` 落盘；别让它"顺便"写文件，那是它唯一做不到的事。
4. **契约只给路径**。派活第一行永远是 `Read <abs>/<契约> before anything else.`——开发读 `agents/developer.md`，审查读 `.workbuddy/skills/code-review/SKILL.md`。不内联正文（抄一份就必然出现两份副本）。
5. **摸底不设计，设计不写码**。阶段 1 只描述现状与约束，阶段 2 才做取舍，阶段 3 才动文件。三者混进一轮，等于没有设计。
6. **跳过必须留痕**。小改动可以跳设计，但 `03-design.md` 里必须有一行 `architect skipped: <理由>`；任务卡检查点不适用写 `n/a`。静默跳过就是把设计决策折进了实现。
7. **裁决时把记忆关掉**。子代理交回的是条目，你只看条目和证据；不要为了替某条 blocking 找台阶，回头去翻开发过程。这一步不再靠自己"忘掉"，但翻旧账的诱惑还在。
8. **审查期间不许改工作区**。`review-guard.sh` 前后快照，非 0 即本次审查作废。
9. **门禁只认退出码**。审查结论只认 `parse-review.py`、设计只认 `check-design.py`，不认「日志看起来没问题」和「我读了一遍觉得可以」。
10. **环境缺失（退出 2）停下报告**，不许当通过继续。打回前先自己复核一次，别把自己的环境问题当成别人的代码问题。
11. **同一门禁最多 2 轮**，第 3 次停下，把证据整理给用户。
12. **打回先判层级**：实现写错了回 3，设计要求本身错了回 2。**不许在错误的设计上打补丁**——草稿被证明错误就废弃重来，这是 pstack 的 Scrap 规则。
13. **不自动 commit/push**，除非用户明确要求（仓库有 `ai-git-hook`，提交时会再过一道）。
14. **你只记指针，不记过程**。每阶段结束，上下文里只留 task-id 和当前阶段；diff、日志、正文都留在盘上。

## 运行目录

`.workbuddy/pipeline/<task-id>/`，task-id 用短横线命名。

```
01-task.md       任务卡（你写）
02-survey.md     摸底（你写，只描述现状）
03-design.md     设计定稿（你写，含候选与否决）
dev.md           开发交接（developer 写）
dev.diff         改动全文（make-diff.sh 生成）
dev.files.txt    改动文件清单
dev.meta.txt     行数与截断标记
review-<slug>.json 每个模型一份原始结论（编排层从返回值落盘）
raw-<slug>.txt   审查子代理的返回原文（落盘前留档，出问题照它复算）
review.json      合并后的最终结论（merge-reviews.py 写）
review-guard.sha 审查前后快照指纹
build/test/lint/verify .log 与 .status
report.md        最终报告（你写）
```

## 状态机

```
0 任务卡 → 1 摸底 → 2 设计 → 3 开发 → 4 审查 → 5 验证 → 6 交付
              ↑        ↑        │        │        │
              └─补约束─┘        └──打回──┴────────┘
               （设计错）        （实现错）
```

任何门禁返回 1 → 按规则 12 判层级后回到 3 或 2；返回 2 → 停下面向用户报告缺什么；全 0 → 6。

## 阶段 0 — 任务卡

把一句话需求补成 `01-task.md`，四节：**需求**、**验收标准**（一条一句、可判定）、**非目标**、**影响范围**。

再加第五节 **检查点**，四条，不适用就写 `n/a`（pstack 的吞吐检查点，用来提前暴露「这活其实该拆」）：

| 检查点 | 怎么答 |
|---|---|
| 拆分 | 能切成几个各自可验证的小单元吗？写建议切分，或 `n/a` |
| 真机 | 需要跑设备看效果吗？需要就记下来，阶段 5 带 `ADB_DEVICE` |
| 人工 | 设计定稿要不要先给用户看？要 → 阶段 2 结束时停 |
| 共享契约 | 碰不碰 `build.gradle` / `AndroidManifest` / 公共方法签名 / `ai-git-hook` |

需求有歧义且影响实现方向 → 先问用户；只是细节不定 → 自己定，写进非目标。

## 阶段 1 — 摸底（只读）

第一步读项目记忆：`.workbuddy/memory/MEMORY.md` 加最近一篇日志，找前车之鉴。然后写 `02-survey.md`：

```markdown
# 摸底 — <task-id>
## 相关文件
- path — 职责一句话（谁调它、活多久）
## 既有约束
- 技术：Kotlin + XML、不用 Compose、minSdk 24、JVM 17
- 项目：memory 里读到的相关教训
## 边界
- 会碰到：...
- 不碰：...
## 未查清
- ...（写出来，别假装清楚）
```

**不写「我打算怎么改」**——那是阶段 2 的事。改动跨 5 个以上文件时，派只读子代理分批读，每批只回「文件 / 职责 / 调用方 / 坑」四元组，不把源码搬进对话。

## 阶段 2 — 设计

先判要不要做：**单文件、无新增类型、无接口签名变化** → 可跳过，在 `03-design.md` 写一行 `architect skipped: <理由>` 就进阶段 3。除此之外都要做。

至少两个**结构不同**的候选（不是同一方案换措辞）：

```markdown
# 设计 — <task-id>
## 数据形状
- 新增/改动的类型、字段、谁持有、活多久（开发按这个写，不是按散文写）
## 候选 A — <名字>
- 调用方怎么用：
- 类型与签名：
- 文件落点：
## 候选 B — <名字>
...
## 选定
候选 X。理由：...
## 否掉的
- 候选 Y：因为 ...
## 实现约束
- 任务卡里没写、但开发必须遵守的约束
```

只想到一个方案就写 `single-candidate because: <为什么真的只有一个>`，不许假装列两个。

```bash
python3 scripts/check-design.py "$TASK_DIR/03-design.md"
# 0 → 进 3；1 → 缺东西，补齐重跑；2 → 文件不存在或为空
```

检查点第 3 条不是 `n/a` → 在此停下，把设计与否决理由给用户，等确认再进 3。用户对形状提异议 → 当作阶段 1 的新证据，重跑 1 和 2，不要在旧设计上打补丁。

## 阶段 3 — 开发

`Agent` 派活，`mode: "acceptEdits"`，prompt 骨架：

```
Read <abs>/agents/developer.md before anything else.

仓库根：<abs>
任务目录：<abs>
设计定稿：<abs>/03-design.md   ← 数据形状以它为准
这是第 <N> 轮。
N > 1 时附失败证据路径：<abs>/review.json 或 <abs>/build.log
```

模型按 `models.md` 的 `开发:` 行；写 `inherit` 就不传 `model`，跟随当前会话。
不传历史对话、不传你的推理、不传上一轮子代理的自述。返回后立刻：

```bash
bash scripts/make-diff.sh "$TASK_DIR"
# 退出码 3 = 无改动 → 直接打回，别进审查
```

## 阶段 4 — 审查（派只读子代理，模型由 models.md 决定）

模型只能靠 spawn 传参，所以这一步**不能自己审**。你只做四件事：派活、落盘、合并、裁决。

1. 先打快照：

```bash
bash scripts/review-guard.sh snapshot "$TASK_DIR"
```

2. 读 `models.md` 的 `审查:` 行。值有几项就派几个子代理，**在一条消息里全部发出**。
   派之前先清掉上一轮的结论，否则重审时旧文件会被一起合并：

```bash
rm -f "$TASK_DIR"/review-*.json "$TASK_DIR"/review-*.json.invalid
```

```
Read <abs>/.workbuddy/skills/code-review/SKILL.md before anything else.

仓库根：<abs>
任务卡：<abs>/01-task.md
设计定稿：<abs>/03-design.md
改动全文：<abs>/dev.diff
改动文件清单：<abs>/dev.files.txt

结论：以 ```json 代码块放在返回内容里，最后加一行 VERDICT。
不要写文件（你跑在只读模式，写盘会失败）。
```

`mode: "plan"`（机制只读）；`model` 取配置里对应的那一项，写 `inherit` 就不传。
**不传**：developer 的返回内容、你的判断、上一轮审查结论。
**不传写入路径**：它写不了，也不该写——落盘是你的活。

3. **把每份返回值落盘**（每个子代理一次；顺序做，别攒到最后）：

```
Write <abs>/raw-<slug>.txt        ← 该子代理返回的原文，一字不改
python3 scripts/save-review.py "<abs>/raw-<slug>.txt" -o "<abs>/review-<slug>.json"
```

`save-review.py` 从返回文本里抽出第一个含 `blocking` 的 JSON（容忍 ```` ```json ```` 围栏和前后散文），规范化写出，然后立刻调判定器：退出 0/1 = 落盘成功（1 只是该模型判 BLOCK），**2 = INVALID** → 重派一次这个模型的审查，不要手工补 JSON。INVALID 的文件会被自动改名成 `.json.invalid`，不进下面的合并。

4. 合并多份结论，再判定：

```bash
python3 scripts/merge-reviews.py "$TASK_DIR"/review-*.json -o "$TASK_DIR/review.json"
# 只有一份时原样保留 blocking；两份以上才启用共识降级

python3 scripts/parse-review.py "$TASK_DIR/review.json"
# 0 = PASS → 5；1 = BLOCK → 回 3；2 = INVALID → 重派一次审查，再失败就停下问用户

bash scripts/review-guard.sh check "$TASK_DIR"
# 0 = 审查期间没人动过工作区；1 = 动过，本次作废；2 = 缺快照（跳了第 1 步）
```

**四桶处理**（pstack 的 lead judgment，裁决权在你）：

| 桶 | 你的动作 |
|---|---|
| `Act on` = blocking | 回阶段 3，把 `file:line` + `issue` + 后果 + `repro` 全带上 |
| `Consider` | 本轮顺手改，或写进报告说明为什么不改 |
| `Noted` | 记进报告，不动手 |
| `Dismissed` | 报告里写一句为什么丢 |

裁决权不等于改判权：**不许删掉一条带 `repro` 的 blocking**。觉得它站不住，就自己把那条 `repro` 跑一遍，跑完证明不成立才能降级，并在报告里写清怎么验的。

多模型的意义在这里：单边命中降 `Consider`，两边独立命中才是阻断。别把它当成"多派一个更保险"，它是**降误报**的手段。

## 阶段 5 — 验证

```bash
bash scripts/gate.sh build  "$TASK_DIR"
bash scripts/gate.sh test   "$TASK_DIR"
bash scripts/gate.sh lint   "$TASK_DIR"
bash scripts/gate.sh verify "$TASK_DIR"
```

**Inconclusive 不算通过**（pstack 的 prove-it-works）：

| 退出码 | 含义 | 你的动作 |
|---|---|---|
| 0 | 真跑通了 | 下一道 |
| 1 | 失败 | 回 3，附日志第一条 `error:` 起 30 行 |
| 2 | 判不了（环境缺失 / 没装上 / 没跑起来） | **停下**报告缺什么，不许记成「未验证」放行 |

`verify` 的日志里必有一行 `LIVE-VERIFY:`——`skipped` 表示没做真机验证，报告必须写明；`installed on <serial>` 表示装上了，但**交互效果仍要人确认**。`lint` 首次可能因下载依赖超时，允许跳过，但报告里必须写「未验证」。

## 打回怎么打

把**具体证据**塞进下一次开发派活，不要只说「没过」：

- 审查 BLOCK → 附每条 blocking 的 `file:line`、`issue`、`why_blocking`、`repro`、`expected_failure`
- 编译失败 → 附 `build.log` 里第一条 `error:` 起的 30 行
- 抽一条 `repro` 自己跑一遍，确认真失败再打回；跑不出来的，说明这条结论不可信，退回阶段 4 重审
- 写明「这是第 N 次，之前这样改过但失败了：<摘要>」，防止它重复同一个错误改法

## 阶段 6 — 交付

`report.md` 必须含七项：

1. 结论：通过 / 部分通过 / 未通过（未通过写明卡在哪一阶段、第几轮）
2. 阶段表：0-5 各阶段结果与退出码
3. 改动文件清单（取自 `dev.files.txt`）
4. 遗留 `Consider` / `Noted` / `Dismissed` 条目及理由
5. **建议提交切分**：按「每步能单独编译验证」切，一行一步，不实际 commit
6. 需要用户亲自确认的事（真机交互、视觉、手感）
7. 本地复现验证的方法（可直接复制执行的命令）

收尾 `git status`，确认只剩预期改动、没有临时文件混入。
