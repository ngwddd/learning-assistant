# 03 · 方案闸门

闸门是**体检报告**，不是判决书。

## 五个维度（各 0–5 分）

| 维度 | 问什么 | 0 分长什么样 | 3 分 | 5 分 |
|---|---|---|---|---|
| `measurable` 终点可测 | 终点能不能量出来 | 只能说「学会」 | 有指标，没有数据来源 | 指标 + 数据源 + 时间点都明确 |
| `feasible` 时间可行 | 内容量 vs 每周可投时间 | 明显超载 | 刚好卡死，没缓冲 | 留 20% 缓冲，且标出过载段 |
| `evidence` 证据充分 | 关键节点有没有靠谱资源 | 全靠模型记忆 | 只有二手系统课 | 关键节点都有一手或二手支撑 |
| `prereq` 前置闭合 | 起点缺口处理了没有 | 起点缺口没处理 | 部分处理 | 缺口变成了显式节点，有补齐计划 |
| `risk` 风险可控 | 外部依赖有没有 B 计划 | 硬依赖（场地/器材/他人） | 有依赖但有替代 | 每处风险都有 B 计划 |

## 打分规矩

1. **低于 3 分必须写理由**（一句人话）。工具会拦：没写就报 `E_SCHEMA`。
2. 分数是「这条路径现在长什么样」的快照，不是「用户行不行」的评价。
3. 不许为了让方案看起来好而抬分。抬一次，后面所有判断都失真。
4. 打完分**不要**自己加一句「综合来看可行」。判定权在用户。

## 落地记录

```json
{
  "stage": "C",
  "dims": {"measurable": 4, "feasible": 2, "evidence": 4, "prereq": 5, "risk": 3},
  "reasons": {"feasible": "每周 6 小时，前两带偏紧，期末周还会断"},
  "risks": ["第 3 带需要安静环境", "期末周会断一周"],
  "verdict": "NOT_JUDGED"
}
```

`verdict` 是常量，永远是 `NOT_JUDGED`。工具会拒绝其他值。

## 给用户看的时候

不要甩分数表。说人话：

> 这份方案我自己打了分，三处偏低：
> **时间紧** —— 每周 6 小时要覆盖 7 个点，前两段会挤，期末那周基本做不了。
> **有外部依赖** —— 第三段需要安静环境，你晚上家里吵就做不了。
> 分数只是记录，走不走你定。

## 校准（将来）

现在**不设门槛**，因为一条真实路径都还没有。等攒到 3–5 条、至少两条走完一个带，再回看：

- 分数高的路径，是不是真的更顺？
- 卡住的地方，是不是分数低的那一维？
- 有没有哪一维其实是多余的？

回看结论写进 `note(backdrop)`，不要直接改 rubric 文字 —— 改了要留痕。

## 常见误用

| 误用 | 后果 |
|---|---|
| 全打 4 分 | 等于没打分，风险一条都看不出来 |
| 用分数代替证据 | 「证据 4 分」但没有一条一手材料 |
| 分数低就劝退 | 闸门不是劝退器；低分只说明「这条路径哪薄」 |
| 打完分偷偷改方案再打一次 | 记录失真；改了就重记一条新的 |

## 门的执行规矩（第 10 轮加）

带 `measure` 的门不是自动闸门，是**给判卷人的清单**。规矩三条：

1. `band_gate` 会返回 `measure_report`，每条 `status: pending`。
2. 判卷必须逐条跑完，再调 `judge_answer(verdict, checks=[{id, passed, evidence}])`。
3. **没有逐条跑 check 的判定不算过关**——`judge_answer` 不带 `checks` 时会明确提示
   「没有逐条 check 的判定，事后无法复核」，这句话不是警告，是不合格标记。

为什么写死：连续四位领域评判（法律 / 会计 / 心电图 / 食品安全）都指出，
只有阈值没有执行时，「门」等于一句话；食品安全那位的原话是
「路径会在没验证过能否独立签字的情况下发毕业卡，且不发报错」。

## 编译契约：门必须长成什么形状（第 23 轮加）

从这一轮起，**没有 `measure` 的带不能编译**（`E_NOGATE`），不再是警告。
`path_compile` 会逐条审下面这些，不过就原样退回：

| 要素 | 要求 | 不过报 |
|---|---|---|
| `measure.checks` | 每带至少一条，每项有 `id` + `kind` | `E_NOGATE` |
| `measure.pass_if` | 非空字符串，写清几条全过才算过 | `E_SCHEMA` |
| `measure.resample` | `{seed, n}`，n ≥ 1；换一批题复采样的依据 | `E_SCHEMA` |
| `n_min` | 该带 `samples` 必须 ≥ 它（`samples` = 这一带计划产出多少份可判定样本） | `E_NOGATE` |
| `min_pass` | 可判「10 里过 8」；`decision_table` 的 credit 只管单行全中 | `E_SCHEMA` |
| `fields` | 至少两项，取自 value/unit/round/verdict/row/term/cite/sign；`round` 要带 `round_to` | `E_SCHEMA` |
| `tolerance` | 要给 `tolerance_kind=abs/rel`（1e-9 这种精度必须写出来） | `E_SCHEMA` |
| `decision_table` | 必须写 `triples`（≥2 项不重复）与 `n_min`，单行只能 `credit=all_or_nothing` | `E_SCHEMA` |
| `hard_fail` / `rubric` | 必须写 `detect`：怎么检出这次零容忍 / 按哪几条打勾 | `E_SCHEMA` |
| `cell_equal` | 必须写 `left` 与 `right`（比哪两处） | `E_SCHEMA` |
| `from_nodes` | 可选；限定这份样本由哪些节点的题产出（防一个带的标定题污染另一个指标的分母） | `E_SCHEMA` |

## 三个语义必须记住（第 25 轮写清）

1. **`min_pass`**：每份样本各自判；这条 check 通过 = 满足的样本数 ≥ `min_pass`
   （默认 = `n_min`）。所以 `all_zero + min_pass=2` 读作「3 份里至少 2 份两端裁切全 0」，
   不是「3 份全 0」。
2. **`tolerance`**：管数值误差（`abs` 绝对 / `rel` 相对，`0` 表示必须完全一致）；
   `round_to` 只管记录精度。两者不是一回事：写 `round_to=2` 不能替代「误差 ≤1/3 档」。
3. **`from_task_kind` + `from_nodes`**：声明这份样本从哪来。声明了却找不到对应题目，
   `band_gate.measure_gaps` 会报 `no_task_of_kind`；样本量不够报 `n_min_gt_samples`。
   声明不是装饰，判卷者按它去取样本。

两条例外说明：

- **`op=exact_match` 被禁用**：它把格式与内容混在一起 —— 格式差一个空格判错，
  格式对但单位错反而判过。数值/单位/修约要分开比，用 `op="fields"` + `fields=[value, unit, round]`。
- **样本量只认两处**：题上的 `task_add(samples=N)` 与带上的 `bands[].samples`。
  曾经有过 `samples_per_task` 系数，它能凭空调大容量、让「12 份样本」在只有 2 道题的带里过关，
  第 24 轮已废弃；真正够不够由 `band_gate.measure_gaps` 用库里题目累加，并报
  `n_min_gt_samples` / `ntasks_short` / `no_task_of_kind`。

## 题型维度 `task_kind`（第 23 轮加）

题目不只是「答一道题」。`task_add` 多一个 `task_kind`：

```
solve   常规求解（默认）
build   造一个东西：方案、表、脚本、报告
debug   给坏模型找错（「这份判定错在哪一步」）
judge   盲测判定（不给标准答案，判它过不过）
explain 讲清为什么（讲给外行听）
```

带可以声明 `task_kinds: [...]`，check 里可以用 `from_task_kind` 指定这份样本由哪类题产出。
最贵的单元（法律检索、会计定位、心电图处置）就靠 `debug` / `judge` 这类题来测，
而不是继续出「解释一下」的题。

## 第 26–28 轮补的硬规矩

1. **各带共用同一套 measure 会被直接拒**（`E_NOGATE`）。门只能判本带主指标；
   共用会导致两个后果：该带能力零覆盖，以及先出现的带要求后出现的产出
   （陶艺那轮就判出死锁：B2 要壁厚，壁厚在 B4 才有）。
2. **基线带只测不考**：`role: "baseline"` 的带只准用 `fields / schema_fields /
   manual_replay / rubric`，带达标阈值的直接用 `rate / cell_value` 会被拒。
3. **`cell_value` 必须写 provenance**：`{source: artifact|manual, artifact, method}`。
   人工读数在执行器里标 `needs_human` —— 机器验不了就说验不了。
4. **`rate` 型 check 要写分母**（`denominator` 或 `window`），否则这个数不可证伪。
5. **`pass_if: all(primary)` + `advisory`**：参考指标不该一票否决，
   否则「定中心好但壁薄的坯」会整带 fail，看不出哪项在进步。
6. **认知时间与练习时间分开**：`budget: {cognitive_hours, practice_hours}`。
   力量训练那轮算过：80 小时的路径里有 74.7 小时就是举铁本身。
7. **练习实测提醒**：`est_minutes` 决定配额；项目题按 7 分钟折会算出 17 倍题量。
