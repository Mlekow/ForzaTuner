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

## 2　先验证工具，再判断调校

### 无需游戏的样例

1. 选「样例 A」的 01 右弯。3.20 秒里，前轴主导的高侧滑累计 1.75 秒，占 54.7%。点击「固定为 A」。
2. 切换「样例 B」的同一弯。前轴占比约 15.6%，相差 −39.1 个百分点，出弯速度差为 0。切换到 02 左弯应提示路线或方向不符。
3. 样例验证曲线、诊断和差值计算。两段人为改变了侧滑输入，无法据此推断某个防倾杆数值的真实效果。样例不会注入 UDP、进入实测对照表或覆盖实测基准。

### 第一次接入 FH6 的核对清单

- 选择同一辆车，在平直路面稳速行驶，并核对挡位、车速、转速、制动与方向。沿同一路线转一个已知方向的弯，对照左右标记。
- 对照游戏内四轮温度和悬架行程。当前按社区实测采用华氏输入，应用统一显示摄氏度，176°F 对应 80°C。官方字段表未注明温标。核对不符时先保留 JSON 和游戏读数。
- 分别收油、带刹、给油过弯。复盘窗口要包含弯前和弯后，避免连续漂移、撞击和故意压路肩。暂停后再查看也可以，最后一段会标为历史。
- **先做 A/A**。设置不变，重复通过至少两次，了解正常的侧滑和出弯速度波动。改车之后尽量使用 A/B/A 的顺序，保持车、路线、天气、胎温、辅助和挡位一致。差异与自然波动相当时保留原设置。
- 记录具体改动，例如「前防倾杆 30.0 → 29.0，干地，手动三挡」。核对两轴侧滑、踏板差异和出弯速度，再用几次干净圈速验证。单弯速度和全圈成绩分别记录。

## 3　怎么读结果

| 线索 | 下一趟优先尝试 |
| --- | --- |
| 带刹阶段前轴侧滑偏高 | 只提前刹车点，先验证入弯速度和带刹影响。 |
| 大油门下后轴侧滑偏高 | 固定挡位和入弯速度，稍晚给油。 |
| 急收油后后轴侧滑 | 试着平缓松油，核对车尾反应。 |
| 无明显干扰、收油或轻油时反复单轴侧滑 | 确认手感与数据一致且防倾杆可调。试着只软化对应轴 1.0 个游戏单位。输入当前滑块值可查看目标。 |
| 两轴同时滑、悬架靠近极限、路面干扰 | 先降一点入弯速度或换干净走线。悬架高压缩并不能单独证明已经触底。 |

驱动形式、零件解锁和滑块范围需要在游戏内确认。重量可以输入 kg 或 lb。前轴配重在页面填百分数，API 与 MCP 填 0 到 1 之间的比例。马力填升级后的峰值，瞬时功率无法替代。弹簧值按 lb/in 对照游戏，车高偏移为 0 表示保留默认值。四驱单独展示前后加减速锁止，中央分配按后轴比例标示。公路四驱先取 65% 后轴，拉力先取 70%。四驱漂移和直线模式保留原中央分配。起点来自经验区间，不能替代车型标定。

## 4　数据与规则边界

- 以游戏时间戳分段。最近 60 秒最多保留 14,400 帧，超过 240 Hz 时实际时间可能更短。重复时间戳和轻微乱序会被跳过。换车、PI 或驱动变化、明显回退、长间断或暂停后恢复会重新分段。3 秒没有新帧时停止显示实时数据，直到恢复或服务重启前可以复盘上一段。
- 至少需要 12 个移动样本和 1 秒有效驾驶。移动门槛为 18 km/h。车速与三轴速度模长的偏差超过 1 m/s 且大于 5% 时计一次不一致。至少 12 个移动样本中有 20% 或以上不一致会暂停诊断。这是解析自检，不能验证所有字段。
- 同向横向加速度绝对值至少 0.30 g、至少 8 帧、持续至少 0.60 秒为一个候选弯道。方向改变或时间间隔超过 200 ms 时分段。弯道编号只在本次窗口内有效。制动超过 20% 优先判为带刹，随后区分给油和轻油。踏板状态不代表几何弯心。
- 侧滑是归一化指标。每轴取两侧绝对值的平均值。两轴均超过 1 时单独统计。单轴超过 1 且高于另一轴的 1.3 倍时记为该轴主导。用相邻样本的时间差累计，至少 200 ms 且占弯道时间 20% 才提示倾向。规则没有消除驾驶风格、路面与轮胎差异，不能识别所有转向问题。
- A/B 需要同来源、车型编号、级别、PI、驱动和方向。两段不能重叠，须完整且没有识别到的干扰。入弯速度差不超过较快一趟的 10%。起中终点的三维距离分别不超过 20 m，每段首尾至少相距 5 m。FH6 不发送赛道 ID，邻近路线仍可能误配。高侧滑占比差值以百分点表示，所有差值均为 B 减 A。
- 油门或制动均值相差至少 10 个百分点、初始平均胎温差至少 10°C 或弯道时长相差超过 20% 时标注干扰。单轮平均温度达到 120°C 时只提示复核。每轮仅有一个温度，不能据此推断胎面内外温差或直接判断外倾角。
- JSON 导出包含本次分析以及最多 361 帧抽样曲线，分析使用窗口全部原始帧。它不包含完整原始 UDP 流。固定的基准保存在当前浏览器。主动保存的调校和对照进入本地 `data/tunes.db` 的 `tunes` 与 `trials` 表。旧方案仍可查看，历史数据不会自动上传。MCP 客户端会接收其调用的工具结果。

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
| `analyze_handling`, `get_handling_diagnosis` | Window of 1–60 seconds, per-bend evidence and controlled tests |
| `calculate_baseline_tune` | Weight in lb, front ratio as a fraction, horsepower, drive and mode |
| `save_tune_to_history`, `get_tune_history`, `get_tune_detail` | Local presets |
| `get_tuning_trials` | Recent paired runs, driver notes and cautions, optionally by car ordinal |

Resources include `telemetry://live`, `telemetry://summary` and `tuning://history`. A useful prompt is “对照我最近一次干净右弯和已保存的试验，区分踏板变化与车辆平衡，只给我一个可回退的动作。”

### API migration and reproducibility

- [Interactive API docs](http://127.0.0.1:8000/docs) include `GET /api/tune/review`, `POST /api/tune/compare` and `GET/POST /api/trials`. Demo variants are `?sample=a` and `?sample=b`. Compare accepts two objects named `a` and `b`, each with `car`, `run_id`, `demo` and a selected `corner`. Saving a pair also needs `change`. The server recomputes the comparison. Only use actual measured runs for the journal.
- This branch accepts the documented 324-byte FH6 packet. It drops unsupported 331/344-byte layouts. Temperatures are converted from the community-observed °F wire scale to °C. Wheel slip is normalized. Wear is null. Compression increases towards 1. Yaw rate uses the local Y axis. No fabricated degree or tire wear metrics.
- Read `source` and `status` before interpreting any results. A disconnected last window is tagged `last_run`. The legacy heuristic score can be null for empty, short, suspect or incomplete evidence. It does not predict lap time. A pinned browser reference and the SQLite journal are separate. JSON trace values are downsampled for plotting.
- The common two differential keys refer to the driven axle on FWD/RWD and the rear axle on AWD. Use the explicit front, rear and center fields for AWD. Keep game spring units on lb/in to avoid display-conversion ambiguity.
- Run `uv run --frozen python -m unittest discover -v`. Synthetic fixtures validate implementation behavior. They cannot establish handling improvements in the game.

### Evidence

[Official FH6 Data Out](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation) defines the layout, localhost, measurement axes and normalized slip. [Captured offsets](https://github.com/Tautellini/ForzaTuningAdvisor/blob/main/Docs/forza-data-format.md) and [independent telemetry notes](https://github.com/ClickClickMedia/Forza-6-telemetry) informed temperature conversion and the speed cross-check. The [ForzaTune guide](https://forzatune.com/guide/the-fully-updated-forza-tuning-guide/) and [ForzaFire drivetrain guide](https://www.forzafire.com/guides/forza-horizon-6-drivetrain-tuning-guide) give different starting points. The project uses conservative starting estimates, with its own thresholds for detection and comparison. [Community discussion of metric spring conversion](https://www.forzafire.com/build/2020-audi-r8-v10-performance-13937) illustrates why the output stays in lb/in.
