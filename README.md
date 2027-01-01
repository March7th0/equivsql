# EquivSQL

> **DuckDB TPC-H 语义等价改写 · 12 个 3VL/NULL/重复行/空组对抗库 · 行级 `ddmin` 最小反例缩减 · 504 次双轨零回退实测**
>
> Counterexample-driven SQL semantic equivalence, adversarial 3VL/NULL/bag/empty-group testing, row-level `ddmin` counterexample shrinking, and DuckDB TPC-H speedup benchmark.

- **🌐 在线交互报告（GitHub Pages）**：[https://march7th0.github.io/equivsql/](https://march7th0.github.io/equivsql/)（离线零 CDN）

---

## 30 秒看懂：它是什么、不是什么、有什么用

- **它是什么**：
  让 AI 优化 SQL 查询时，最坑的是**「样本库幻觉」**：新 SQL 在测试库上跑得又快结果又对，一上线遇到空值（`NULL`）、重复行或空分组就悄悄算错账。**EquivSQL** 在 DuckDB 里建了 12 个专门“找茬”的对抗边界库，一旦算错就用 `ddmin` 自动缩减出几行**最小反例表**喂回给 AI，实测 **504 局**看反例表能不能把幻觉清零。
- **它不是什么**：
  它**不是**生产数据库查询优化器，也不是替代 DBA 审计的工具。
- **它有什么用**：
  证明了“只用干净样本库复测，幻觉率仍停在 **`4.2%`**；把几行最小反例表喂回去，真等价率冲到 **`100% (72/72)`**、幻觉清零、还能保持 **`1.21×`** 加速”。

## 详情与核心实测结果 (TL;DR)

SQL 优化改写最隐蔽的风险是 **「样本库幻觉（Sample-DB Illusion）」**：改写后的 SQL 在干净样本库（TPC-H `sf=0.05`）上**完全一致且更快**，却在遇到 `NULL` 外键、三值逻辑（`NOT IN` / `>= ALL`）、重复行扇出、空组（`0` vs `NULL`）、并列排序或边界日期时悄悄返回错误结果。

EquivSQL 在 DuckDB 官方 TPC-H 模式之外构建了 **12 个确定性对抗边界库**，一旦改写出现语义分歧即用 **行级 `ddmin`** 缩减出几行最小反例表，量化对比三种反馈模式（`one-shot`、只看样本库的 `sample-test-feedback`、看最小反例表的 `cex-db-feedback`）。

### 核心实测结果（504/504 次零回退试验，累计 `1,370,549` tokens，0 次基础设施/回退错误）

#### Track 1 · `hard_nohint`（主实验：12 个零提示复杂 SQL 改写，`n=216`）

| 反馈模式 | 干净 TPC-H 通过 | 12 库真等价 (Wilson 95% CI) | 样本库幻觉 | 几何平均加速比 | 均值 Token |
| --- | ---: | ---: | ---: | ---: | ---: |
| `one-shot` | 69/72 (95.8%) | 66/72 (91.7%) `[83.0%, 96.1%]` | 3/72 (4.2%) | 1.06× | 3,673 |
| `sample-test-feedback` | 72/72 (100.0%) | 69/72 (95.8%) `[88.5%, 98.6%]` | **3/72 (4.2%)** | 1.16× | 2,937 |
| **`cex-db-feedback`** | 72/72 (100.0%) | **72/72 (100.0%)** `[94.9%, 100.0%]` | **0/72 (0.0%)** | **1.21×** | 3,763 |

- **只靠干净样本库无法消除幻觉**：`sample-test-feedback` 把干净 TPC-H 拉到 `100%`，但样本库幻觉仍停留在 **`3/72 (4.2%)`**（与 `one-shot` 完全一致）；接入 `ddmin` 最小反例表后，`cex-db-feedback` 达到 **`72/72 (100.0%)` 真等价（vs `one-shot`: `p = 0.02804`；vs `sample-test-feedback`: `p = 0.2448` ns，受限于 `n=72` 功效）、`0` 幻觉、且几何平均加速最高（`1.21×`；注：仅在各臂 `equiv_ok` 子集 `66/69/72` 上计算，存在幸存者偏差）**。
- **全量合并（Track 1 + Track 2，`n=504`）**：`cex-db-feedback` **`168/168 (100.0%)`** vs `one-shot` **`158/168 (94.0%)`**（Fisher 双侧 **`p = 1.702e-03`**；vs `sample-test-feedback`: **`p = 0.1228`** ns），幻觉从 `5/168`（`one-shot`）和 `4/168`（`sample-test-feedback`）降至 **`0/168`**（合并幻觉 `cex` vs `one-shot`: `p = 0.0606` ns；且 `one-shot` Track 1 的 6 次失败中含 3 次非幻觉失败）。

#### Track 1 分模型配置拆解（`M4-low` 再次成为帕累托冠军）

| 模型配置 | `one-shot` | `sample-test-feedback` | `cex-db-feedback` |
| --- | ---: | ---: | ---: |
| **`minimax-m4-low`** (`--effort low`) | 22/24 (91.7%, ill=2, `1,545` tok) | 22/24 (91.7%, ill=2, `1,671` tok) | **24/24 (100.0%, ill=0, `1,968` tok)** |
| `minimax-m4-high` (`--effort high`) | 21/24 (87.5%, ill=1, `2,433` tok) | 23/24 (95.8%, ill=1, `2,143` tok) | 24/24 (100.0%, ill=0, `2,171` tok) |
| `minimax-m3.1-flash` (`thinking`) | 23/24 (95.8%, ill=0, `7,041` tok) | 24/24 (100.0%, ill=0, `4,998` tok) | 24/24 (100.0%, ill=0, `7,149` tok) |

> 与兄弟项目 `March7th0/mutkill`、`March7th0/faultforge` 一致：`MiniMax-M4 --effort low` **在 `cex-db-feedback` 下**拿下 **24/24 (100%)、0 幻觉**，Token 仅为 `M3.1-Flash` 的 **1 / 3.63**（`1,968` vs `7,149`）（注：零反馈 `one-shot` 与 `sample-test-feedback` 下则是 `M3.1-Flash` 正确率略高：`23/24, 24/24` vs `22/24, 22/24`）。

#### Track 2 · `hinted_control`（对照组：16 个显式提示 SQL 任务，`n=288`）

- `one-shot`：`92/96 (95.8%)`, `ill=2/96 (2.1%)`, `spd=1.12×`, `1,980` avg tok
- `sample-test-feedback`：`95/96 (99.0%)`, `ill=1/96 (1.0%)`, `spd=1.15×`, `2,009` avg tok
- `cex-db-feedback`：`96/96 (100.0%)`, `ill=0/96 (0.0%)`, `spd=1.17×`, `2,508` avg tok

> **🌐 在线交互报告（GitHub Pages）**：[https://march7th0.github.io/equivsql/](https://march7th0.github.io/equivsql/)（含 **28 个 SQL 陷阱与 `ddmin` 缩减最小反例表浏览器**、柱状图与 Fisher 表）
> 离线本地副本：[`benchmark/results/report.html`](benchmark/results/report.html)（克隆后双击打开；GitHub 网页直接点击仅显示源码） · 机器核验原始数据：[`benchmark/results/results.json`](benchmark/results/results.json)

---

## 诚实的方法论边界

1. **严格的 `sample-test-feedback` 停机规则**：我们在发布前修正了早期的停机条件泄漏——在 `sample-test-feedback` 中，只要干净 TPC-H 样本库通过即立即停机交付（绝不偷看 12 个对抗库的结果），并移除了任务级提示词中的边界暗示；`cex-db-feedback` 才接收真实对抗分歧与 `ddmin` 缩减反例表。
2. **零静默回退与严格校验**：`runner.py` 与 `verify_results.py` 硬性断言 `modelReplacement` 为空、每轮 `turn_actual_models` 非空且严格等于 `turn_models`、Token 算术逐条精确相等、网格单元唯一无重复，并全量比对 `compute_summary(trials) == stored`。
3. **同集反馈、轮次预算与聚类统计披露**：本轮 12 个对抗库同时用于 `cex-db-feedback` 反例反馈与最终评分（后续版本应引入独立 held-out 对抗库）；`one-shot` 为 `max_turns=1` 而反馈臂为 `max_turns=3`（因此提升同时包含多轮尝试预算）；`72`/`168` 条记录按任务与配置聚类且未做多重比较校正，Fisher p 值仅作探索性参考；本轮 `sample-test-feedback` 提示含 `speedup_x` 而 `cex-db-feedback` 不含。
4. **有限对抗库 ≠ 形式化证明**：文中“12 库真等价”均指在 12 个确定性对抗边界库上未观察到分歧，不构成一般 SQL 查询的数学完全等价证明；速度测量（中位数 3 次）易受短查询噪声影响，未给出 CI。
5. **Token 口径**：`total_tokens = input_tokens (300,395) + output_tokens (944,945) + cache_read_tokens (125,209)`，未按模型单价/缓存折扣折算美元。

---

## 快速复现与 CLI 使用

```bash
pip install -e ".[dev]"
ruff check src tests benchmark
pytest -q -W error                                # 33 tests (含 28 任务 DuckDB 双轨自审)
python benchmark/verify_results.py --expected-min 504

equivsql list-tasks
equivsql verify hard_not_in_nested_part --mode naive
equivsql verify hard_not_in_nested_part --mode golden
equivsql report benchmark/results/results.json -o benchmark/results/report.html
```

---

## 致谢与署名

- 项目作者与维护：**March7th0**
- 架构设计、独立审核与验证：**Antigravity（Gemini Neon）**
- 基准执行引擎：**MiniMax Code**（`MiniMax-M3.1-Flash`、`MiniMax-M4` low/high effort）
- 许可证：[MIT License](LICENSE)
