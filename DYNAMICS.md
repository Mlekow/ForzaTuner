# 推头和甩尾，先分清发生了什么

ForzaTuner 用于 FH6 抓地驾驶。打开「样例 A → 02 左弯 → 固定为 A → 复跑 A」。左后轮在给油时转得比右后轮快，车尾也开始向外滑。先保持挡位、渐进给油，避开路肩。只在两趟原设定数据相近、同样的问题仍然出现时，才试算后轴加速锁止从 50% 到 52%。若两轮转为一起打滑，恢复原值。

![合成样例 A 的第二个弯，左后轮纵滑与车身响应](docs/vehicle-response.png)

复盘还会把每次响应与[本车相似操作下的历史范围](LEARNING.md)比较。本文描述单次过弯的判断与建议顺序。已有充分历史但表现仍属本车常见范围时，助手会暂缓试调。

## 1　同样的手感，下一步可能相反

单趟只给现象、可疑原因和下一趟的验证动作。先排除操作、路况与信号问题，再做两趟相同设定的对照。下表最后一栏是本项目的**试验步长**，尚未用真实游戏遥测标定。每次最多改一项，pp 表示百分点。

| 侧滑起点附近的线索 | 优先验证 | 复现后可试的唯一改动 |
| --- | --- | --- |
| 两轴一起滑，或先后在不同阶段滑 | 同时滑时只降低入弯速度约 5 km/h。先后滑时分开复核带刹和给油 | 保持原值 |
| 一轮接近完全伸展，尤其是压路肩后内轮空转 | 避开路肩和坡顶，检查悬架卸载 | 保持原值，暂缓调差速器 |
| 同一轮反复接近完全压缩 | 换平整走线并确认压缩余量，单靠行程不能认定触底 | 问题轴车高 +1 格 |
| 换挡或离合与失稳重合 | 同挡复跑以排除扭矩变化 | 保持原值 |
| 带刹推头或甩尾，问题轴有持续纵滑而另一轴很低 | 检查 ABS 和松刹速度。带刹会同时要求轮胎减速和转弯，纵滑本身不能证明抱死 | 确认滑块方向和负担较大的轴后，该轴制动力占比 −1 pp |
| 仅在松刹附近出现，或带刹但缺少上述纵滑证据 | 渐进松刹，或只把刹车点提前约 5 m | 保持原值 |
| 入弯收油推头或甩尾 | 固定挡位缓收油，检查载荷转移和发动机制动 | 前驱动轴推头可试减速锁止 −1 pp，后驱动轴甩尾可试 +2 pp |
| 轻油稳态，前轴或后轴先失去抓地 | 同速同线复跑，核对转向和车身。如果该轴侧倾刚度占比高，左右轮负荷差可能过大 | 推头只软化前防倾杆，甩尾只软化后防倾杆，均为 −1.0 游戏单位 |
| 给油后内侧驱动轮单独纵滑且转得更快 | 排除卸载，保持挡位，逐渐加油。提高锁止可能把外轮也推到抓地极限 | 该轴加速锁止 +2 pp |
| 给油后两只驱动轮一起纵滑 | 放缓给油，核对牵引力控制和挡位。仅靠扭矩再分配未必有用 | 保持原值，无法判断锁止方向 |
| 驱动轴只在给油时失衡，轮速有效且未见高纵滑 | 晚 0.2 秒给油，分清加速载荷转移和左右轮转速受限的影响 | 该轴加速锁止 −2 pp，若开始单轮空转则还原 |

前驱车的后轴、后驱车的前轴不会收到差速器试调值。四驱按出现问题的轴检查，先保留中央分配。带刹、松刹、收油和给油都按起点附近的实际输入判断。面板的前、中、后段只表示估算弯内距离的三等分，不能确定几何弯心。

## 2　车身有没有跟着方向转

线性单轨模型在平路、小角度、稳态转弯时可写成 `δ ≈ L/R + K·a_lat/g`，其中 δ 为等效前轮转角，L 为轴距，R 为半径，K 以 rad/g 表示。FH6 Data Out 给出的是玩家转向输入，缺少前轮实际转角、轴距和轮胎侧偏刚度。手柄滤波、辅助和轮胎饱和也会影响响应。因此本工具只比较**同一弯内短时间的变化**，不拟合绝对不足转向梯度或轮胎力。

1. 每轴取两轮归一化侧滑指标绝对值的均值。两轴都超过 1 时单列。单轴超过 1 且超过另一轴的 1.3 倍时，累计该轴主导的时间。累计至少 200 ms 且占整弯至少 20%，再找首段持续至少 200 ms、包含至少三个采样区间的事件。不同轴均达到占比门槛时另作混合处理。
2. 用该段起点作为零时刻，在同一个弯内分别取之前和之后各 200 ms。按游戏时间戳裁剪区间、用区间起点值按时长加权。定义 `σ` 为横向加速度符号，右弯为 +1。取 `u = VelocityZ`、`v = VelocityX`、`r = AngularVelocityY`。
3. 比较下列量。横摆只取大小，避免依赖未确认的横摆正方向。角速度换向时跳过。

| 量 | 计算 | 解释 |
| --- | --- | --- |
| 向弯内的转向输入 s | `σ × Steer × 100 / 127` | 百分比，回正或反打会使其下降 |
| 每单位前进距离的车身转动 q | `1000 × abs(r) / u` | rad/km，API 字段 `curvature`。速度方向也会变化，因此不能当作轨迹曲率 |
| 速度向外偏角 β | `−σ × atan2(v, u)`，换成度 | 速度方向相对车头偏向弯外为正。测量点位置未确认，不能等同于质心侧偏角或轮胎侧偏角 |

- **推头线索**　前轴主导，同时 s 增加至少 5 pp、q 增幅不超过 3%，或者 s 变化在 ±3 pp 内而 q 下降至少 10%。
- **甩尾线索**　后轴主导，同时 s 增加不超过 3 pp、q 增加至少 12%、β 增加至少 1° 且后窗均值至少 1°。这能排除一部分驾驶员主动加大转向的情况。
- **不确定**　若车身与轮胎方向相反，标记 `conflict`。没有明显响应标记 `neutral`，条件不足标记 `unavailable`。只有 `supported` 才可能进入试调。弯道半径变化、驾驶修正、路面倾斜和转向延迟仍可能产生相似信号。

### 质量筛选

每窗至少三个采样区间，间隔不得超过 80 ms。要求向前速度至少 10 m/s、均值横摆至少 2°/s、前窗向弯内转向至少 5%、两窗平均车速变化不超过 12%。倒挡、明显车速不符、过大俯仰或侧倾（绝对值 > 0.30 rad）、横向或垂直速度过大（分别超过前向速度的 27% 或 15%）都会暂停判断。

平面运动近似满足 `AccelerationX ≈ dv/dt + σ·u·abs(r)`。按采样区间检查残差绝对值的时间加权均值，两窗都须不超过 `max(2.5 m/s², 0.35 × 平均绝对横向加速度)`。这是信号一致性检查。测量噪声、坡度和未建模的三维运动可能让有用的弯段被排除。

### 轮位和发生时机

判定依据是起点**之后** 200 ms 内、多个条件在同一帧满足的最长连续时间。左右轮交替打滑不能相加成双轮打滑。纵滑均取归一化 `TireSlipRatio` 的绝对值，不能用来计算真实轮胎纵滑百分比。

- 任一轮行程 < 0.04 或问题轴行程 > 0.96 持续至少 120 ms，优先检查卸载或压缩。车高试验要求两次都是同一轮。疑似行程问题和换挡会阻止差速器建议。
- 带刹要求制动 > 20%。若制动时油门低、问题轴至少一轮纵滑 > 1、另一轴两轮均 < 0.8 持续至少 120 ms，才考虑制动力占比。收油线索回看最多 400 ms，从至少 60% 降至约 10% 以下。减速锁止只考虑弯内前 40% 且起点制动 ≤ 5% 的收油事件。
- 给油要求起点油门 ≥ 30%，并检查低制动、低离合下的持续给油。内轮独滑要求内轮纵滑 > 1、外轮 < 0.8、外轮转速绝对值 > 1 rad/s 且内轮快过外轮 10% 以上，持续至少 120 ms。双轮纵滑须同轴两轮都 > 1 达 120 ms。另一轴高纵滑持续 80 ms 时暂不定位。只有四轮都未出现高纵滑且问题轴两轮转速可信，才考虑降低加速锁止。

## 3　怎样检验这次改动

1. **固定 A，原设定再跑**。两次均要求完整、干净、同车同弯，走线、胎温和分段操作接近。两次要有相同问题轴、挡位、操作情境和原因线索，车身响应都支持，起点相对位置和问题轴侧滑占比各相差至多 10 pp，出弯速度相差至多 2 km/h。复现但没有单个可调项时显示 `hold`。另做驾驶动作试验时选「只改操作」，不要当作原设定复跑。
2. **只改一项得到 B，再还原 A**。记录车辆、升级、辅助、天气、游戏内原值和新值。三趟两两核对。若 B 目标轴侧滑占比低于两次 A、差异都至少 5 pp 且至少达到两次 A 的波动，再检查代价。另一轴或双轴侧滑增加、出弯变慢、悬架行程不足或驱动轮出现新的持续纵滑，都会降低保留 B 的理由。具体界限见[复测规则](QUICKSTART.md)。填写滑块读数后，可按[单项参数效果](EFFECTS.md)比较不同步长。B 的侧滑消失时，仍按 A 的起点在三趟的同一相对距离处检查车身响应。
3. **保留反例**。整弯另统计各驱动轴内轮单独纵滑和两轮共同纵滑的最长连续时间。即使 B 已经没有侧滑事件，B 达 120 ms 而两次 A 都未达到时，仍会列出新出现的纵滑。A/B/A 只是复核线索，需多组复跑和圈速验证。
4. **采集标定样本**。优先在同一台车、同一游戏版本、同一输入设备下，找平路定半径弯、带刹入弯和低挡给油弯。先独立记录手感、出现位置与操作，再看模型结果。分别保留正常、推头、甩尾以及信号冲突的 JSON。按车与弯道分开校准和验证，分别统计误报、漏报和放弃判断的比例。避免只挑能触发提示的记录。导出包含路线等信息，分享前自行检查。

### 可复现的样例

| 样例 A | 前后窗测量 | 复跑时的判断 |
| --- | --- | --- |
| 01 右弯，3.15 s | 向弯内输入 35.6% → 46.1%，q 保持 9.70 rad/km，前轴侧滑主导占整弯 54.7% | 轻油前轴失衡，优先检查前防倾杆 |
| 02 左弯，10.60 s | 输入 46.4% → 45.2%，q 从 11.36 增至 19.90 rad/km，向外偏角 0° → 1.36°，左后轮独滑并超速 200 ms | 给油甩尾线索，先复核内轮空转，再看后轴加速锁止 |

以上由程序构造，用于验证分支逻辑。样例不会写入驾驶历史。可执行 `uv run --frozen python -m unittest tests.test_vehicle_motion tests.test_priorities tests.test_attribution -v`，或运行服务后打开[样例 JSON](http://127.0.0.1:8000/api/tune/review?sample=a)。

## Implementation notes

[Corner detection](src/tuning/corners.py) finds a sustained slip event. [Motion and wheel evidence](src/tuning/dynamics.py) compares two 200 ms windows and ranks competing explanations. [Priorities](src/tuning/priorities.py) gives a driving check first. [Attribution](src/tuning/attribution.py) permits one reversible setup step after an unchanged, matched repeat and checks for trade-offs on return to A. [API validation](src/api/evidence.py) rebuilds the recommendation from compact summary fields. Original telemetry and declared changes remain the user's responsibility.

The JSON plot is sampled. Inspect `motion_windows` for original channels either side of the event, indexed by zero-based `corner_index` and game `onset_ms`. Read `corner.dynamics.motion.state` before interpreting `cause`. An unsupported or conflicting response cannot unlock a setup step. The wheel-slip thresholds, window lengths and step sizes are uncalibrated project choices.

## 资料与适用范围

- [Forza 官方 FH6 Data Out](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation) 定义输入、局部坐标轴、轮速和归一化轮胎字段。
- [Ryu, Stanford, 2004，第 2 章](https://ddl.stanford.edu/sites/g/files/sbiybj25996/files/media/file/2004_thesis_ryu_state_and_parameter_estimation_for_vehicle_0.pdf#page=31) 以及 [MathWorks 单轨模型](https://uk.mathworks.com/help/vdynblks/ref/bicyclemodel.html) 说明平面运动与稳态转向模型的假设。
- [Gadola、Chindamo 与 Lenzo，机械限滑差速器研究](https://engineeringletters.com/issues_v29/issue_3/EL_29_3_02.pdf) 讨论左右轮扭矩再分配和横摆力矩的相互作用。[Paradigm Shift Racing 调校流程](https://www.paradigmshiftracing.com/uploads/4/8/2/6/48261497/setupflowchart.pdf) 讨论内轮空转与锁止量。机械原理不能直接确定游戏里的滑块映射。
- [OptimumG 底盘调校问答](https://optimumg.com/vehicle-setup-and-kinematics-qa-series/) 与 [ForzaTune 游戏调校指南](https://forzatune.com/guide/the-fully-updated-forza-tuning-guide/) 用于选择验证顺序和试调方向。具体数值和筛选门槛由本项目自行选定，仍需实测。
