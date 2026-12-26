# 同一台车，改多少才值得复试？

先在仪表盘选 **样例 A → 01 右弯 → 固定为 A → 复跑 A**，展开「其他实测改动」。下图是两种**合成**的前防倾杆试验，各有三组独立的 A/B/A 示例。30 → 29 让前轴侧滑占比中位数降低 10 个百分点，出弯快 0.6 km/h。30 → 28 虽然降低了 14 个百分点，但后轴增加 7 个百分点，出弯慢 2.8 km/h。此时优先复试 29。两种改法都不能套在原值为 31 的车上。

![两个合成改法的目标轴、另一轴和出弯代价](docs/slider-effects.png)

这个例子只演示排序规则。样例 A、B、复跑 A 三趟单独做的还原核对是另一组演示。两者都不写入本地实测库。

## 第一次实测

已有通过筛查的 A/A 录像时，建议使用[引导式 A/B/A](ABA.md)自动核对整批试验和自然波动。以下步骤适用于手动固定 A、保存单组对照和积累历史估计。两种流程分别展示，同一趟只计一次。匹配的有效记录合并进入[本车推荐和校准](RECOMMENDATIONS.md)。

1. 选一个能反复跑的固定弯。载入原设定，在「实时遥测 → 车型基准 → 管理」给当前整套配置取名，区分轮胎、升级、辅助、设备、天气和路况。先正常驾驶以建立[车型基准](LEARNING.md)。开始试验前点「暂停学习」，避免试调污染日常参考库。暂停时仍能核对和主动保存试验。
2. **A₁** 用原设定过弯，在「复盘实测」固定 A。原设定再跑一次，确认症状重复、输入相似。若提示先检查驾驶或信号，先解决这些问题。
3. **B** 在游戏里只改一个滑块。在同一路线复跑，选「只改调校」，填参数、原值和试调值。点击「固定 B，准备恢复 A」。三趟共用原配置名。
4. **A₂** 在游戏里手动还原，重新过弯后点「已恢复 A，核对三趟」。照游戏填写实际还原值，确认只改了一项且路况一致，点击「保存对照」。若无法确定当前数值，选「只记备注，不学习」。
5. 下一组重新采集并固定全新的 A。三趟均不能与已纳入的组共用。连续记录无效、变慢和改善的结果。相近间隔完成各趟，尽量控制轮胎状态。比较两种步长时可交替先试的步长，减少练习顺序影响。
6. 至少三个合格的完整三趟试验才有机会得到估计。再次以原设定复跑，查看当前症状下的候选值、收益、历史范围和代价。在「调校库」展开旧试验可看保存时快照，点「查看当前估计」按当前有效记录重算。误录可先排除，再重新保存正确的组。若一趟已被其他组占用，需先处理冲突。

[官方 Data Out 字段](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation)能提供车辆、轮胎和动态信号，无法读回滑块、赛道 ID、路况或完整的改装清单。工具不能确认玩家真的只改了一项，也不能自动应用调校。**把 B 留作长期方案时另建配置名**，不要让原值相同但其他部件已变的试验混在一起。

## 如何从三趟得到一组观察

- **先选目标。** 用第一趟 A 的单轴症状决定目标轴。滑动占比是目标轴主导的高侧滑持续时间除以完整弯道时长。另一轴主导、双轴同时高侧滑单独记录。占比从 40% 降到 30% 是 −10 个百分点。轮胎的归一化侧滑读数不直接表示角度。
- **匹配条件。** A₁、B、A₂ 两两核对，要求完整且干净、车型编号、级别、PI、驱动和配置标签一致。沿用[复测门槛](QUICKSTART.md)，包括路线地标偏差不超过 5 m、入弯速度差小于 3 km/h、入弯胎温差小于 10 °C、弯前与 20 段分段输入检查。两个 A 必须复现同一轴、原因、挡位和车身响应，位置差和侧滑占比差各不超过 10 个百分点，出弯速度差不超过 2 km/h。跨试验也要匹配当前 A 和历史 A₁。
- **核对实际使用。** 从入弯到 A₁ 症状所在距离段，三趟都要出现所测的挡位。制动项要求弯前或到该段的制动至少 5%，加速锁止及中央分配要求油门曾达到 20%，减速锁止要求油门曾低于 20%。这些是参与条件的粗筛，不能代替轮上扭矩测量。
- **先算差，再聚合。** 单组的侧滑占比、车速与向外偏角变化都取 `B − (A₁ + A₂) / 2`。例如 A₁ 为 40%，A₂ 为 44%，B 为 32%，变化为 −10 个百分点。两次 A 相差 4 个百分点，B 分别减少 8、12 个百分点。用两次 A 夹住 B 有助于减弱缓慢漂移，消除线性趋势需要等时间间隔。工具不假定漂移一定线性，也不把三趟当三次独立试验。
- **再看同一位置的车身响应。** 每 5% 弯道距离预留一个 200 ms 窗口，按 A₁ 的侧滑起点选择最近的距离边界。即使 B 不再侧滑也在原位置取样。比较单位前进距离的车身转动 q 和向外偏角 β，q 的变化取 `100 × (B / mean(A₁,A₂) − 1)`。三趟须挡位一致，车速跨度最多为 5 km/h 和最低速度的 5% 中更小者，转向、油门、制动跨度分别不超过 5、10、8 个百分点。两次 A 的 q 相差超过均值 10% 或 β 差超过 0.75° 时放弃局部比较。缺测保留为空，不去附近找更有利的窗口。
- **决定是否净改善。** B 相对两个 A 的目标轴占比降幅都要至少 5 个百分点，且都不小于两个 A 的差距。局部动态必须可核对，还要通过下列代价检查。输入不一致、还原漂移或证据缺失可能导致整组只记日志。单纯没有改善和明确变差的合格试验仍进入分母。

### 哪些代价会挡住推荐

| 检查项 | 触发条件 |
| --- | --- |
| 问题转移 | 另一轴主导或双轴同时侧滑占比相对任一次 A 增加至少 5 个百分点 |
| 减速换抓地 | 相对任一次 A，出弯速度下降超过 2 km/h，或弯内最低速度下降超过 3 km/h |
| 原问题恶化 | 目标轴占比比两次 A 都高至少 5 个百分点 |
| 动力与悬架 | 新出现至少 120 ms 的驱动轮持续纵滑，或出现压缩、卸载、行程不足线索 |
| 车身响应 | B 车身响应与侧滑指向冲突，或 q 增加至少 12% 且 β 增加至少 1°。改善前轴时，q 下降至少 12% 也需警惕 |

这里的代价只覆盖本弯可观测信号。零次触发不能保证其他弯、重刹稳定性、温度、磨损或圈速都不受影响。若 B 连走线都难以维持而被排除，仍应人工复查这趟。只看匹配成功的组可能低估极端副作用。

### 怎样决定「改多少」和「预计改善多少」

按车辆、原配置、弯道和症状筛选，再按 **参数 × 原值 × 试调值** 分组。30 → 29、31 → 30、30 → 28 分别统计。仅在已试过的组合中比较，禁止把某一步收益等比例放大。每项显示中位数、最小值、最大值和有效组数。范围是观测极值，不能解释为置信区间或下一趟的保证。

| 状态 | 决策 |
| --- | --- |
| 积累中 | 可核对局部动态的组少于 3，且没有触发代价。只展示观测 |
| 保留原值 | 任一有效组触发代价，或样本足够后净改善比例低于 75%，或目标轴变化中位数高于 −5 个百分点 |
| 可按原值复试 | 至少 3 组可核对局部动态、净改善比例达到 75%、目标变化中位数不高于 −5 个百分点，且无已记录代价 |

局部动态缺失的有效组保留其可用指标，计入总组数，不能记为净改善。优先显示可复试的改法，上表是基本门槛。[本车推荐](RECOMMENDATIONS.md)还会核对最近批次、当前 A/A 波动和预测偏差，按扣除波动和误差后的分数排序。建议仅对对应的原值成立。分组越多，偶然挑中好结果的机会也越大。选定一项后，最好在另一场驾驶中再做独立确认，比较干净圈速和主观可控性。

**手动试验的预测核对** 从第 4 组起，如果本组 A₁ 之前已纳入的同一改法达到了推荐条件，则先用这些历史组算出预测，再加入本组。误差为本组变化减此前预测。预计 −10 个百分点、实际 −6，偏差就是 +4 个百分点，表示改善少了 4 个百分点。还会显示出弯速度的偏差和目标读数是否落在原有范围内。旧快照不因后续排除或重新纳入而改写。

## 可复现检查与限制

[四份公开 FH6 录制](LEARNING.md#实录回放与证据)合计 4,951 条原始或重建记录，经本机 UDP 回放后参数试验数仍为零。这些录制没有标明单项改动和还原，无法验证特定车辆调多少会改善多少。合成回放已覆盖独立复测、换轴滑动、弯心减速、输入变化、同趟重放、相同原值的不同调幅、预测误差及排除后重算。

```powershell
uv run --frozen python -m unittest tests.test_parameters tests.test_measurement tests.test_effects -v
```

方法参考 NIST 的[分组控制干扰因素](https://www.itl.nist.gov/div898/handbook/pri/section3/pri332.htm)、[测量漂移假设](https://www.itl.nist.gov/div898/handbook/mpc/section3/mpc3312.htm)和[追加确认试验](https://www.itl.nist.gov/div898/handbook/pri/section4/pri46.htm)。固定顺序 A/B/A 仍受熟练度、胎温和操作适应影响。所有数值门槛均为项目初始规则，尚未用标注过的真实 FH6 调校组标定。

## Local API and storage

- `GET /api/tune/parameters` lists 37 [slider records](src/tuning/parameters.py) across all drives. Check the returned units and driven axles. The limits and increments validate entries. Actual availability depends on the car and installed parts. Use absolute ride height in inches, spring rate in lb/in, pressures in psi and aero in lb. Use the same convention for brake balance on every run.
- `POST /api/trials` accepts the usual `a`, `b`, `restored`, `intent: "setup"` and an optional structured `setting` as below. A note is optional with this object. Legacy notes are never parsed into slider records. Demo saves are rejected.

```json
{
  "setting": {
    "parameter": "arb_front",
    "before": 30,
    "after": 29,
    "restored": 30,
    "confirmed": true
  }
}
```

- The [receiver](src/db/baselines.py) adds a private measurement fingerprint, receipt time and [20 local response windows](src/tuning/measurement.py) to each bounded bend summary. A save checks all three against the receiver in a single SQLite transaction. Missing or expired evidence cannot train. The checks guard against accidental edits and exact replays. UDP senders can still simulate new drives.
- The journal in `data/tunes.db` keeps the measurements, driver statement and snapshot. The [trial_effects index](src/db/effects.py) stores eligible trials and the reference bend including route coordinates. Resetting a car baseline leaves the explicitly saved journal and index intact. There is no automatic upload.
- `POST /api/tune/compare` returns an `observation` for measured return tests. A matched unchanged pair can receive `effects` from earlier trials only. Inspect [groups](src/tuning/recommendations.py) for exact starting values, sample counts, individual risk counts and per-metric ranges. `effect_test` and `effect_hold` replace generic steps when a measured decision is available.
- `GET /api/trials/{id}/effects` and MCP `get_parameter_effects(trial_id)` recalculate the active history for a verified trial. `POST /api/trials/{id}/use` accepts `{"enabled":false}` or `{"enabled":true}`. Disabling keeps the original snapshot. An active pass cannot count twice, even across different sliders. Re-enabling starts a new enrollment time. Use a fresh pair for a new forecast.
