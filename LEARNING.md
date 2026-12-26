# 这台车平时怎么过弯

在 FH6 中，同样的转向输入，不同车的车身响应可以相差很大。ForzaTuner 用这台车以前在相似操作下的表现作为参照。**能学到的是你和这辆车的常见响应。** 如果一直有相似的推头习惯，历史范围里也可能包含它。圈速、驾驶感受和单项试验仍是决定是否保留改动的依据。

![样例 A 第二个弯与六条合成参考的比较](docs/car-baseline.png)

图为内置合成样例，使用独立的六条模拟参考。横摆 / 距离比参考中位值高 77.7%，速度向外偏角也增大，后轮先滑。只有在原设定复跑并核对内轮空转后，工具才会提示一项后轴加速锁止试验。

## 第一次开车时

1. 按[上手指南](QUICKSTART.md)连接 Data Out。实时遥测的「车型基准」默认开启，后端在驾驶时自动收集完整弯道，无需每个弯点保存。
2. 在「管理」里取一个容易复用的配置名，如「干地手柄 A」。车型编号、级别、PI 和驱动会自动区分。更换同 PI 的方案、轮胎、转向设备、辅助或天气时，手动切换名称。这个名称和学习开关对所有车生效，各车样本独立。
3. 先正常开几圈，选固定路线、暖胎、同挡、相近速度和踏板，保留入弯前与出弯后直线。复盘的「历史匹配」显示当前弯能用上几个历史弯。**至少 5 个相似的旧弯**才能开始个性化判断。已学 30 个弯也可能只有 2 个匹配。
4. 正式试调前，先在实时遥测中「暂停学习」。这样会冻结参考库，仍可以看对照并保留判断摘要。用原设定跑两次，固定 A，再选「原设定复跑」。只有原有的[动态证据和优先级](DYNAMICS.md)也支持时，才考虑试一项改动。改成 B 后恢复 A，核对代价。想把 B 作为长期方案时，另取配置名再开始学习。

### 为什么同样的推头线索会得到不同建议

下面两车为自动化测试构造的对照。相同的前轴侧滑、转向增加和横摆响应，只有正常表现不同。单位为 rad/km，表示每前进一公里的车身转动量，不能直接换算成路线半径。

| 对照 | 以前相似操作的中位值 | 常见范围 | 本次 | 两次重复后的建议 |
| --- | ---: | ---: | ---: | --- |
| 甲车 | 12.80 | 11.26–14.34 | 9.70 | 转动偏少。排除走线影响后，可只试前防倾杆 −1.0，复核能否回到原范围 |
| 乙车 | 9.70 | 8.54–10.86 | 9.70 | 转动仍在常见范围，保留设定，先检查走线和手感 |

样本不够时，工具仍可展示明确标注的通用试调量。两趟中任一趟已有历史区间，另一趟也必须给出同向支持，才能显示车型专属试调。基准过于分散、两趟配置名不符、记录待写入或重置后无法查询时，暂缓相关试调。日常基准只提供通用试验步长。另行保存的[单项 A/B/A 试验](EFFECTS.md)可以估计某个实际起止值的变化幅度与代价。两类样本分开使用。

## 每个弯如何贡献一次参考

- **分段**　[接收器](src/telemetry/listener.py)只转交通过解析与时间顺序检查的驾驶帧。退出驾驶、倒转、换车和长间断会分段。弯道结束后再等超过 100 ms 的边界数据。切换配置、暂停或重置时放弃跨越切换点的片段。
- **准入**　完整、干净、分段操作可解析，入弯前至少 300 ms 连续记录，弯内间隔不超过 80 ms。排除明显车速异常、胎温缺失或过高、悬架行程极限和高滑移。累计主导侧滑达 120 ms，或归一化纵滑 / 侧滑绝对值连续超过 1 达 120 ms 的弯不进入参考库。异常弯仍可接受诊断。
- **观察**　每个窗口包括相邻的两段 200 ms。检查横摆、局部速度和横向加速度的一致性，排除换挡、离合操作与横摆换向。正常弯按约 100 ms 或更长间隔取点，并补充明显的踏板变化点，每弯至多 40 个。显示时取最靠近时间中点的有效窗口。遇到持续侧滑时，固定在滑动起点对照，避免挑选偏差最大的时刻。
- **匹配**　仅按驾驶条件选相似窗口。当前窗口和历史窗口必须同方向、同挡位。用下表各差值除以对应上限后计算平方和，任一项超限则不匹配。每个旧弯只取最接近的一点，最多 15 个弯。横摆响应和偏角不参与选邻居。这里允许不同弯道相互参考，单项试验仍要求同弯同路线。
- **时间顺序**　先读历史并评估本趟，后写入。已形成稳定区间时，逐点过滤异常训练窗口。刷新、重新选时间窗、MCP 查询都不训练。相同游戏起止时间且参考点相同的重放不再计票。不同时间戳的重编码或来自其他程序的合成 UDP 仍可能被当作新驾驶，请用离线工具做测试。

| 输入条件 | 前 200 ms 最大差 | 后 200 ms 最大差 |
| --- | --- | --- |
| 车速 | 当前值 8% 与 10 km/h 中较小者 | 同左 |
| 向弯内转向 | 6 个百分点 | 5 个百分点 |
| 制动 | 10 个百分点 | 8 个百分点 |
| 油门 | 14 个百分点 | 12 个百分点 |
| 四轮平均胎温 | — | 10 °C |
| 整段 400 ms 的转向变化范围 | 两段合看，最大差 16 个百分点 | — |
| 窗口分界点在弯内的时间占比 | 最大差 16 个百分点 | — |

## 如何读判断

使用[动力学说明](DYNAMICS.md)中的横摆 / 距离 q 与速度向外偏角 β。对匹配的每个量计算中位数和中位绝对偏差 MAD。参考带半宽为 `max(下限, 3 × 1.4826 × MAD)`。q 的下限为 0.7 rad/km 和中位值 12% 中的较大者，β 下限为 0.8°。q 半宽超过 1.5 rad/km 和中位值 35% 中的较大者，或 β 半宽超过 2.5°，则显示波动过大。这是工程筛选范围，没有统计置信度含义。

- 前轴主导、车身响应支持、q 低于历史下限，且 β 未超过上限，才提示本车推头线索。
- 后轴主导、车身响应支持、q 和 β 都超过历史上限，才提示本车甩尾线索。
- 只有参考范围异常时，不推断部件故障。两趟都支持同一机制时，`personal_test` 提供原设定 A 的参考范围、试调项与回退提示。复查时只比较相似输入和位置。如果侧滑消失后工具改用弯内中间窗口，勿将两处读数直接相减。

## 实录回放与证据

下表为本版本的实测结果。三份原始记录合计 4,676 包，按游戏时钟去重并排除菜单后有 3,435 个驾驶帧。通过离线检查和本机 UDP 回放核对，6 个候选弯中 4 个因质量筛选退出、1 个缺少可信响应窗口、1 个可加入基准。另有一份从 CSV 重建的独立短片。没有任何一辆车达到 5 个相似历史弯，因此这些记录只能验证接收、筛选与学习流程。

| 固定版本来源 | 原始条数 | 有效驾驶帧 | 候选弯 | 学入 |
| --- | ---: | ---: | ---: | ---: |
| [自由漫游，#3413](https://github.com/dikeckaan/forza-horizon-6-telemetry-dashboard/blob/603e9bad70e75fb11065d41fbeb4282fe9bfead3/tests/fixtures/fh6-freeroam.fhs) | 1,199 | 909 | 2 | 1 |
| [冲刺赛含倒转，#4268](https://github.com/dikeckaan/forza-horizon-6-telemetry-dashboard/blob/603e9bad70e75fb11065d41fbeb4282fe9bfead3/tests/fixtures/fh6-sprint-rewind.fhs) | 1,500 | 1,186 | 4 | 0 |
| [直线加减速，#3767](https://github.com/connorf25/forza-horizon-6-mechanic/blob/6908ce5e85ed6438e6f45f82462c7d2043f05b74/captures/test1.bin) | 1,977 | 1,340 | 0 | 0 |
| [FH6 Logger CSV，#269](https://github.com/Nick-P-Orr/ForzaHorizon6_Logger/blob/6f86d1ef5ca80cfa572faef4285d132883e2c46a/sample_telemetry.csv) | 275 | 144 | 0 | 0 |

一个影响实现的细节出现在 #3413 的右弯。该车在第 4 挡、约 136.5 km/h 时，从打满方向迅速回正。后窗平均转向约 37.5%，但整个窗口内的转向变化幅度达 100 个百分点。若只匹配平均值，会误把它和稳定保持 37.5% 的输入归到一起。当前模型将这两种情况分开。

在仓库根目录运行下列检查。替换为实际录像路径，不会写入驾驶数据库。支持原始连续 324 字节包、带小端 32 位长度前缀的记录、FHS1 和 Nick-P-Orr 格式 CSV。CSV 缺少车辆分组和碰撞字段，碰撞筛选不完整。普通仪表盘导出的复盘 JSON 缺少完整逐帧输入，不能当作原始训练流。单次离线检查假定同一辆车使用同一配置。

```powershell
uv run --frozen python -m scripts.check_capture .\fh6-freeroam.fhs --json
uv run --frozen python -m unittest tests.test_learning tests.test_capture -v
```

## Storage and API

Learning defaults to on in the local receiver. Each vehicle and profile retains up to 240 reference bends and 240 comparison-only summaries in `data/tunes.db`. Baseline tables store input and response summaries, without raw packets or world coordinates. Pausing freezes the reference set and keeps comparison summaries. A scoped reset clears that vehicle/profile’s baseline rows. Existing user-saved trials, their effect index, JSON exports and browser pins remain separate. Receiver summaries now include a comparison fingerprint and a compact 20-point response grid for matched slider trials. No public recordings are bundled or preloaded.

- `GET /api/learning` shows the receiver’s current car, profile, saved count, mode and latest result. `POST /api/learning` accepts `label` and `enabled`. `POST /api/learning/reset` requires the current profile label, ordinal, class, PI and drivetrain. The selected name and mode persist across restarts.
- Read `corner.benchmark` on review, analysis and MCP diagnosis. The assessment uses only prior bends. Demo history is synthetic and separate. Comparisons retrieve the recorded verdict using the vehicle, run ID and time interval. The server ignores submitted benchmark claims. Check `attribution.status` for `personal_test`, `personal_hold` or `profile_mismatch`. A setup step remains a manual experiment.
- Code paths cover [window selection and matching](src/tuning/learning.py), [local storage](src/db/baselines.py), [the live worker](src/api/learning.py), [setup decisions](src/tuning/attribution.py) and [offline replay](scripts/check_capture.py).

### 依据和局限

[FH6 官方数据说明](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation)定义字段。[NIST 对 MAD 的说明](https://www.itl.nist.gov/div898/handbook/eda/section3/eda35h.htm)与[时间序列验证的先后约束](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html)用于选择稳健统计和验证方法。所有距离门槛、窗口和步长是项目初值。路面坡度、转向辅助、驾驶风格及车况仍可能影响比较。真实效果需要按车辆和输入设备分开，用后续未参与学习的弯段、驾驶反馈和多组 A/B/A 复测检验。
