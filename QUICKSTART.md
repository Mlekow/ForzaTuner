# ForzaTuner · 从一次驾驶到一次可复核的调整

## 1　启动与接收

在 Windows 上安装 [uv](https://docs.astral.sh/uv/)，从项目根目录运行 `uv run --frozen python main.py`，或双击 `start.cmd`。项目要求 Python 3.11+。启动脚本只在本机提供网页，浏览器打开 [127.0.0.1:8000](http://127.0.0.1:8000)。保持终端开启，按 Ctrl+C 停止。

在 FH6 的 **设置 → HUD 和游戏玩法** 开启 Data Out。同机使用 `127.0.0.1` 和端口 `20777`。不同设备发送到运行 ForzaTuner 的电脑时，在游戏中填写接收电脑的局域网地址。只运行一个接收实例。网页底部显示已解析包数、总包数和最新包长度。

| 现象 | 先检查什么 |
| --- | --- |
| 服务离线 | 查看终端是否成功启动，确认网页和 API 使用同一个端口。 |
| 等待 UDP，收到 0 包 | 进入可驾驶状态，确认 IP 和端口。查看 [接收状态](http://127.0.0.1:8000/api/status) 的 `listener.listening` 和 `listener.error`。 |
| 收到包但解析数不增加 | 查看 `last_bytes`。只按 FH6 公开的 324 字节格式解析，其他长度或非有限数值会被排除。 |
| 有曲线但暂停诊断 | 查看车速一致性、驾驶时长和有效样本。菜单、回放、暂停、倒转或比赛结束均可能停发。 |
| 改车后无法比较 | 核对车型、PI、驱动、方向、路线、入弯速度、数据是否重叠及是否有干扰。改装导致 PI 变化时需要重建基准。 |

游戏与服务之间是单向 UDP。默认网页与 MCP API 使用本机 HTTP 8000。UDP 接收器沿用 20777 端口，监听所有本机网络接口。建议只在可信网络使用。前端使用本地 Canvas，无需图表 CDN。

### 让助手学习这台车

进入「实时遥测 → 车型基准 → 管理」。本地自动学习默认开启，换车自动分开记录。先取一个能区分调校、轮胎、辅助和路况的配置名。在常跑的路线正常驾驶几圈后复盘，查看「历史匹配」与常见范围。一个弯无论持续多久，最多计一次。至少需要 5 个相似的历史弯，早期通用建议会单独标明。

手动试验前点击「暂停学习」，还原原始设置后再恢复。引导式 A/B/A 录制期间自动暂停学习。暂停期间仍保存对照摘要。清空基准只影响选中车辆的当前配置，已有对照日志和浏览器固定记录单独保留。旧记录失去基准时请重新跑，避免混用。详见[原理、公开录像验证与离线回放](LEARNING.md)。

想验证调校建议，先在一份本机录像中连续跑同一弯 12 趟，保持原设定。停止录制后会出现「同弯 A/A 复测」。核对目标、趟数、标注及每对驾驶条件，再决定是否进入 A/B/A。详见[自动复测与判据](AA.md)。

通过后在 A/A 报告中选一个参数，填 A 和 B，点「开始录制 A₁」。另录 **3 组 × 3 趟**，每趟只过一次目标弯。离开弯道后停车，在游戏中改好下一趟数值，登记实值再开跑。每组都按 A₁ → B → A₂ 跑足三趟，最后一次还原后跑完再停止录制。核对各阶段并确认控制条件，查看[改善、代价和保留建议](ABA.md)。

确认后，完整合格批次会自动进入「调校库 → 调校效果库 · A/B/A」。再次核对同弯 A/A 时，可以查看[优先参数、具体调幅、预计改善和代价](RECOMMENDATIONS.md)，点击「带入试验计划」后核对原值。每批新录像都会对照已有的开录前预测。

多趟驾驶可点「开始录制」。停止后打开本机录像，选择弯段并固定 A，在整份录像中按位置查找后续同弯。逐帧回放、质量提示、文件位置与故障恢复见[录制与复测指南](RECORDING.md)。

## 2　先验证工具，再判断调校

### 无需游戏的样例

1. 选「样例 A」的 01 右弯。3.20 秒里，前轴主导的高侧滑累计 1.75 秒，占 54.7%。点击「固定为 A」。
2. 选「样例 C」。平均制动和平均油门都没变，前轴占比降到 15.6%。看对照图，制动有 0.30 秒挪到了稍后的位置。工具会指出输入差异，暂不评价调校。
3. 选「复跑 A」。这次两趟都在相近位置、相近输入下出现前轴侧滑，查看「本车参数效果」，比较 30 → 29 和 30 → 28 的合成示例。切换到 02 左弯应提示路线或方向不符。
4. 选「样例 B」的第一个弯。前轴占比也降到 15.6%，操作更接近 A。点「固定 B，准备恢复 A」再选「复跑 A」。三趟占比为 54.7%、15.6%、53.1%，两次基准相差 1.6 个百分点，B 比两次基准的均值低 38.3 个百分点。出弯速度相同。点「结束复测」即可继续普通对照。

再选「样例 A → 02 左弯 → 固定为 A → 复跑 A」。车身转动增多，左后轮单独纵滑且转速偏高。在后轴差速器加速锁止栏填 50，试算结果为 52%。填 99 时提示余量不足。切换到「只改操作」后，试调值应消失。[车身响应面板与模型说明](DYNAMICS.md)列出了不同情况的判断依据。

这些数值由程序构造，用于验证分析路径，不能推断某个防倾杆数值的游戏效果。样例不会注入 UDP、进入实测对照表或覆盖实测基准。

### 在实测时选对试验类型

暂停学习并固定 A 后，保持同车型、升级、辅助和路况再跑。点击「复盘实测」，选择同一弯道，在「B 改了什么？」中选择实际操作。游戏不会报告你是否真的改过调校。不确定时保留「尚未说明」。

| 选择 | 下一步 |
| --- | --- |
| 原设定复跑 | 检查侧滑出现的位置和两趟之间的波动。若输入、走线、胎温等接近，且同一轴反复出现相似的侧滑与车身响应，再看能否隔离出一个可调项。 |
| 只改操作 | 保持设定，只改变一个动作。看输入差异出现在侧滑之前、同一区间还是之后。较晚的动作可能是驾驶员的修正。 |
| 只改调校 | 只动一个滑块。两趟匹配后在「单项调校」填原值和试调值，固定 B。手动还原 A，复跑同一弯道，复盘并点击「已恢复 A，核对三趟」，填实际还原值并确认后「保存对照」。 |

相同改法至少需要三组独立且可核对车身响应的 A/B/A 才能估计改善。每组重新固定 A，不共用趟次。旧文字备注仅供查阅。在「调校库」中可以排除错误记录并重算。详见[如何测量参数效果和代价](EFFECTS.md)。

浏览器在本地分别保留样例和实测的 A、待复测的 B 及其备注。清除基准也会结束待复测状态。明确保存的每项试验独立保存在 SQLite。缺少分段输入或车身响应的旧基准仍可查看差值。重新采集两趟后再判断试调。

### 把单弯试验扩展到整圈

在普通录像里展开「整圈与多弯分析」，选完整计时圈或连续多个弯。核对条件后查看同一改法的收益、代价和下一轮优先方案。若要测圈速，先用短录像核对两次过线，再录 12 圈 A/A 和三组独立的 A/B/A。每阶段需先登记再过线两次。[录制方法和判据](TRACK.md)。

### 验证两项改动是否值得一起用

用通过整圈 A/A 的普通录像对照历史，打开「多参数协同优化」。先核对两项原值与目标读数，再按提示另录三组共 15 个独立计时圈。三项试验至少需 27 个新圈。先看组合能否稳定快过最佳简化方案，再看各弯副作用和后续复测误差。[组合录制与判据](COMBINATIONS.md)。

### 在圈数预算内找更快的方案

进入「自适应调校」，选两到三个滑块的原值与范围终点，设置新圈预算。第一轮按原值 → 候选 → 原值跑 3 个独立计时圈。确认后逐轮更新，已有领先方案时每轮跑 4 圈。至少连续三组达标或四组三胜才晋级。[自适应调校与停止条件](ADAPTIVE.md)。

### 第一次接入 FH6 的核对清单

- 选择同一辆车，在平直路面稳速行驶，并核对挡位、车速、转速、制动与方向。沿同一路线转一个已知方向的弯，对照左右标记。
- 对照游戏内四轮温度和悬架行程。当前按社区实测采用华氏输入，应用统一显示摄氏度，176°F 对应 80°C。官方字段表未注明温标。核对不符时先保留 JSON 和游戏读数。
- 分别收油、带刹、给油过弯。复盘窗口要包含弯前和弯后各至少半秒，避免连续漂移、撞击和故意压路肩。暂停后再查看也可以，最后一段会标为历史。
- **先做 A/A**。两趟可单独对照，正式筛查建议按同一设定连续跑 12 趟，了解正常的侧滑和出弯速度波动。改车之后尽量使用 A/B/A 的顺序，保持车、路线、天气、胎温、辅助和挡位一致。差异与自然波动相当时保留原设置。
- 记录具体改动，例如「前防倾杆 30.0 → 29.0，干地，手动三挡」。核对两轴侧滑、踏板差异和出弯速度，再用几次干净圈速验证。单弯速度和全圈成绩分别记录。

## 3　怎么读结果

| 线索 | 下一趟优先尝试 |
| --- | --- |
| 带刹阶段前轴侧滑偏高 | 只提前刹车点，先验证入弯速度和带刹影响。 |
| 给油后甩尾 | 固定挡位，先渐进给油。查看内后轮是否单独空转、两轮是否一起纵滑，或压路肩造成卸载。三者的调整方向不同。 |
| 松刹后不久出现侧滑 | 保持入弯速度，试着平缓松刹。 |
| 急收油后后轴侧滑 | 试着平缓松油，核对车尾反应。 |
| 无明显干扰、轻油稳定过弯时反复单轴侧滑 | 确认手感与数据一致且防倾杆可调。试着只软化对应轴 1.0 个游戏单位。输入当前滑块值可查看目标。 |
| 两轴同时滑、悬架靠近极限、路面干扰 | 先降一点入弯速度或换干净走线。悬架高压缩并不能单独证明已经触底。 |

驱动形式、零件解锁和滑块范围需要在游戏内确认。重量可以输入 kg 或 lb。前轴配重在页面填百分数，API 与 MCP 填 0 到 1 之间的比例。马力填升级后的峰值，瞬时功率无法替代。弹簧值按 lb/in 对照游戏，车高偏移为 0 表示保留默认值。四驱单独展示前后加减速锁止，中央分配按后轴比例标示。公路四驱先取 65% 后轴，拉力先取 70%。四驱漂移和直线模式保留原中央分配。起点来自经验区间，不能替代车型标定。

## 4　数据与规则边界

- 以游戏时间戳分段。最近 300 秒最多保留 72,001 帧，超过 240 Hz 时实际时间可能更短。重复时间戳和轻微乱序会被跳过。换车、PI 或驱动变化、明显回退、长间断或暂停后恢复会重新分段。3 秒没有新帧时停止显示实时数据，直到恢复或服务重启前可以复盘上一段。
- 至少需要 12 个移动样本和 1 秒有效驾驶。移动门槛为 18 km/h。车速与三轴速度模长的偏差超过 1 m/s 且大于 5% 时计一次不一致。至少 12 个移动样本中有 20% 或以上不一致会暂停诊断。这是解析自检，不能验证所有字段。
- 同向横向加速度绝对值至少 0.30 g、至少 8 帧、持续至少 0.60 秒为一个候选弯道。方向改变或时间间隔超过 200 ms 时分段。弯道编号只在本次窗口内有效。制动超过 20% 优先判为带刹，随后区分给油和轻油。踏板状态不代表几何弯心。
- 侧滑是归一化指标。每轴取两侧绝对值的平均值。两轴均超过 1 时单独统计。单轴超过 1 且高于另一轴的 1.3 倍时记为该轴主导。用相邻样本的时间差累计，至少 200 ms 且占弯道时间 20% 才提示倾向。规则没有消除驾驶风格、路面与轮胎差异，不能识别所有转向问题。
- A/B 需要同来源、车型编号、级别、PI、驱动和方向。两段不能重叠，须完整且没有识别到的干扰。入弯速度差不超过较快一趟的 10%。起中终点的三维距离分别不超过 20 m，每段首尾至少相距 5 m。FH6 不发送赛道 ID，邻近路线仍可能误配。高侧滑占比差值以百分点表示，所有差值均为 B 减 A。
- 油门或制动均值相差至少 10 个百分点、初始平均胎温差至少 10°C 或弯道时长相差超过 20% 时标注干扰。单轮平均温度达到 120°C 时只提示复核。每轮仅有一个温度，不能据此推断胎面内外温差或直接判断外倾角。
- 即时复盘 JSON 包含本次分析以及抽样曲线（60 秒内最多 361 帧，更长窗口约 6 Hz，最多 1,801 帧），分析使用窗口全部原始帧。它不包含完整原始 UDP 流。曲线保留检测到的持续侧滑起点。另在 `motion_windows` 保留完整、干净弯段的事件前后各 200 ms 逐帧字段及边界采样，供复核瞬时轮滑。固定的基准保存在当前浏览器。主动保存的调校和对照进入本地 `data/tunes.db` 的 `tunes` 与 `trials` 表。已核对的参数试验另有 `trial_effects` 索引。旧方案仍可查看，自动收集的弯道摘要单独保存在同一数据库的 `response_bends` 表，按车和配置保留最近 240 个参考弯和 240 个仅供对照的弯。历史数据不会自动上传。MCP 客户端会接收其调用的工具结果。

### 归因检查如何工作

以下阈值是本项目用来筛选试验的初值。这些规则尚未用真实 FH6 驾驶记录标定。路线判断只近似匹配，仍需在游戏内确认同一个弯和相近走线。

- **单趟时序**　针对累计时间最长的侧滑类型，寻找连续至少 200 ms、至少 3 个采样区间的第一段。点击「定位持续侧滑」可查看起点原始帧。单次持续事件可以存在于未达到整弯 20% 提示阈值的记录中。若入弯前已经侧滑，真实起点可能更早。带刹或给油阶段按事件开始时判断。最多回看连续的 400 ms，制动从超过 20% 降至约 5% 以下、油门从至少 60% 降至约 10% 以下分别作为松刹和收油线索。
- **信号质量**　单弯内车速核对失败的帧达到 20%，或相邻帧间隔超过 100 ms，无法参与对比。弯道边缘前后 100 ms 的路肩、手刹等也会阻止比较。短暂低于横向加速度门槛又恢复同向转弯的片段按不完整处理。
- **位置与输入**　对车速按时间做梯形积分，把每趟弯内距离各分成 20 段。踏板和有符号转向按区间距离加权，挡位取区间中点。转向是控制输入，无法换算为车轮转角。任一段输入相差至少 30 个百分点，或连续两段同方向相差至少 15 个百分点，都会标出。挡位连续两段同向相差至少一挡也会提示。相对于两趟已知的侧滑起点判断先后。若变化介于两个起点之间，则单独标注。分段较粗，晚出现的差异可能属于修正动作。
- **可以看差值，仍需复跑的情况**　每弯少于 20 个采样区间、一个区间覆盖超过 10% 距离、缺少胎温或入弯前连续 300 ms 输入时，无法判断。两趟入弯差至少 3 km/h、弯前最多 400 ms 内输入均值差至少 15 个百分点、弯长差超过较长一趟的 10%、五个等距位置任一点相隔超过 5 m，或前述踏板、胎温、时长明显不同，都暂缓归因。侧滑后才发生的修正也会降低可比性。
- **试调门槛**　原设定重复通过，要求两趟均有相同的主导轴、挡位、操作情境和原因线索，且车身响应都能印证。侧滑起点在弯内相对位置相差至多 10 个百分点，该轴占比差至多 10 个百分点，出弯差至多 2 km/h。先验证驾驶操作和路面，再按[试调表](DYNAMICS.md)决定是否只改一个参数。两轮一起纵滑时，即使复现也保留当前锁止。
- **还原核对**　A、B、A₂ 要两两匹配。同段驾驶中的时间必须有先后且不重叠。纳入参数学习还要依次核对接收器记录，设置由用户确认。以第一趟 A 的明确单轴问题为目标。两次 A 的目标轴、试验提示、原因或位置明显不同，侧滑占比差超过 10 个百分点，或出弯差超过 2 km/h，提示基准变化。B 的占比需在两次 A 的范围之外，与两次 A 的差都至少达到 5 个百分点且不小于基准波动。若目标轴侧滑减少，同时另一轴或双轴增加至少 5 个百分点，或出弯慢了超过 2 km/h、弯内最低速度慢了超过 3 km/h，会提示代价。若 B 新增连续至少 120 ms 的内驱动轮单独纵滑或同轴双轮纵滑，也会提示代价。两次 A 都需要车身响应支持，B 的响应不能与主导轴相反。即使三趟符合预期，也需要多组复测和圈速佐证。

## English · operations and integration

Run `uv run --frozen python main.py` and open [the dashboard](http://127.0.0.1:8000). Select EN. Enable FH6 Data Out on the same PC at 127.0.0.1, UDP 20777. Only run one receiver. Drive on a straight, check gear, speed, steering and temperatures against the game, then capture a complete bend including the approach and exit. Check [receiver status](http://127.0.0.1:8000/api/status) if it stays idle.

Start with two unchanged passes to estimate variability. Pin a complete, undisturbed bend as A. Test one change and repeat the pass. Review B minus A, including pedal inputs and exit speed. Revert to A and repeat to check if the effect persists. Track conditions, assistance settings, installed parts and actual changes are unknown to the receiver. Record them manually. For drifting and drag racing, disregard grip-based handling scores.

### MCP

The dashboard owns UDP. The separate stdio service reads live data and reviews over HTTP and uses the same SQLite file for saved records. Start the dashboard before querying live data. For clients using an `mcpServers` map, replace the example working directory with your checkout.

```json
{
  "mcpServers": {
    "forza-tuner": {
      "command": "uv",
      "args": ["run", "--frozen", "python", "src/mcp/server.py"],
      "cwd": "C:\\repos\\ForzaTuner"
    }
  }
}
```

| Tool | Use |
| --- | --- |
| `get_live_telemetry` | Current frame or explicit idle/unavailable state |
| `get_suspension_status` | Four-wheel compression and extension |
| `analyze_handling`, `get_handling_diagnosis` | Window of 1–300 seconds, per-bend evidence and controlled tests |
| `calculate_baseline_tune` | Weight in lb, front ratio as a fraction, horsepower, drive and mode |
| `save_tune_to_history`, `get_tune_history`, `get_tune_detail` | Local presets |
| `get_tuning_trials` | Recent paired runs, driver notes and cautions, optionally by car ordinal |
| `get_guided_effects` | List guided batches by car or pass a recording ID for the frozen prediction, error and [current estimates](RECOMMENDATIONS.md) |
| `get_parameter_effects` | Active [single-slider estimates](EFFECTS.md) matched to a verified trial ID, including ranges and risks |

Resources include `telemetry://live`, `telemetry://summary` and `tuning://history`. A useful prompt is “对照我最近一次干净右弯和已保存的试验，区分踏板变化与车辆平衡，只给我一个可回退的动作。”

### Car baselines

The receiver learns locally by default. Pause learning before testing a setup change and resume after a return to A. Pause still records comparison summaries. Review the [matching rules and API](LEARNING.md) and inspect `corner.benchmark` before interpreting `attribution.adjustment`. A different setup at the same PI, assists, input device or weather requires a different profile label.

### API migration and reproducibility

- [Interactive API docs](http://127.0.0.1:8000/docs) include `GET /api/tune/review`, `POST /api/tune/compare` and `GET/POST /api/trials`. Demo variants are `?sample=a`, `b`, `c` and `a2`. Compare accepts two objects named `a` and `b`, each with `car`, `run_id`, `demo` and a selected `corner`. Saving a pair needs `change`. A setup return test can supply a structured `setting` instead. The server recomputes the comparison. Only use actual measured runs for the journal.
- Pass each original corner object including its `profile`, `event`, `test`, `bias`, `travel_limit_ms` and `dynamics`. Optional `intent` values are `unknown` (default), `repeat`, `driver`, `setup`. For `setup`, supply an optional third pass named `restored`. Check `comparable` first, then read `return_check` if present, otherwise `attribution`. A raw delta can be valid even if the inputs differ. A return check compares three passes pairwise. Its status is a review prompt, never a causal estimate.
- Timing uses the first sustained event on the leading axle or both axles. Control overlays use 20 bins of relative distance estimated by integrating speed. Approach, line, gear, temperature, entry speed and input changes can all block a setup conclusion. Stored history preserves the declared intent and per-pass evidence. Old references without profiles only support deltas. The former corner-level `lift_ms` overlap counter is replaced by `event.lift_ms`, the delay from throttle release to onset, or null when no qualifying release was seen.
- This branch accepts the documented 324-byte FH6 packet. It drops unsupported 331/344-byte layouts. Temperatures are converted from the community-observed °F wire scale to °C. Wheel slip is normalized. Wear is null. Compression increases towards 1. Yaw rate uses the local Y axis. No fabricated degree or tire wear metrics.
- Read `source` and `status` before interpreting any results. A disconnected last window is tagged `last_run`. The legacy heuristic score can be null for empty, short, suspect or incomplete evidence. It does not predict lap time. A pinned browser reference and the SQLite journal are separate. JSON trace values are downsampled for plotting. `motion_windows` preserves unsampled channels near clean events. Read [model notes](DYNAMICS.md) before interpreting `dynamics.motion`, `dynamics.cause` or `attribution.adjustment`. A repeated symptom with status `hold` does not identify a single component.
- The common two differential keys refer to the driven axle on FWD/RWD and the rear axle on AWD. Use the explicit front, rear and center fields for AWD. Keep game spring units on lb/in to avoid display-conversion ambiguity.
- Run `uv run --frozen python -m unittest discover -v`. Synthetic fixtures validate implementation behavior. They cannot establish handling improvements in the game.

### Evidence

[Official FH6 Data Out](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation) defines the layout, localhost, measurement axes and normalized slip. [Captured offsets](https://github.com/Tautellini/ForzaTuningAdvisor/blob/main/Docs/forza-data-format.md) and [independent telemetry notes](https://github.com/ClickClickMedia/Forza-6-telemetry) informed temperature conversion and the speed cross-check. The [ForzaTune guide](https://forzatune.com/guide/the-fully-updated-forza-tuning-guide/) and [ForzaFire drivetrain guide](https://www.forzafire.com/guides/forza-horizon-6-drivetrain-tuning-guide) give different starting points. The project uses conservative starting estimates, with its own thresholds for detection and comparison. [Community discussion of metric spring conversion](https://www.forzafire.com/build/2020-audi-r8-v10-performance-13937) illustrates why the output stays in lb/in.

[Reading telemetry](https://www.mccarbon-group.com/blogs/race-engineering/reading-telemetry-lap-time) informed the time and distance views. [From driver feedback to setup changes](https://www.mccarbon-group.com/blogs/race-engineering/driver-feedback-setup-changes) explains why repeating A can expose a moving baseline. Both use illustrative examples. The numeric filters here are project heuristics.
