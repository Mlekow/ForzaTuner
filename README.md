# ForzaTuner · Forza Horizon 6

[中文](#中文) · [English](#english) · [Quick start & calibration](QUICKSTART.md) · [推头、甩尾与试调优先级 / Vehicle dynamics](DYNAMICS.md) · [车型基准 / Car baselines](LEARNING.md) · [参数效果 / Slider effects](EFFECTS.md)

## 中文

在同一个弯道，先检查驾驶操作是否一致，再试一项调校并恢复原设定复测。ForzaTuner 在本机接收 FH6 的 Data Out，提供中英文仪表盘、本地规则分析和可选的 MCP 工具。游戏设置由玩家手动应用。

### 开始使用

安装 [uv](https://docs.astral.sh/uv/) 后，在 Windows 双击 `start.cmd`，或在项目根目录执行以下命令。

```powershell
uv run --frozen python main.py
```

打开 [本机仪表盘](http://127.0.0.1:8000)。首次运行可能需要下载 Python 和依赖。图表、字体和分析均可在依赖安装完成后离线使用。

- **先试样例**　打开「样例 A」，选 01 右弯并固定为 A。切到「样例 C」看整弯平均值漏掉的刹车时机差异。再选「样例 B」→「固定 B，准备恢复 A」→「复跑 A」，核对三趟结果。样例由程序合成，独立于实测数据和历史库。
- **车型基准**　连接后默认自动学习，在实时遥测中展开「车型基准」即可暂停、切换配置或重置本车基准。累计至少 5 个相似的历史弯后，复盘会对照这辆车平时的转动和向外偏角。正式试调前先暂停学习。更换同 PI 的调校、辅助或轮胎时切换配置名。[查看实录验证与原理](LEARNING.md)。
- **接入游戏**　在「设置 → HUD 和游戏玩法」开启 Data Out。同机填 `127.0.0.1`、UDP 端口 `20777`，开始驾驶。无需预先运行管理员脚本。
- **同弯 A/A 自动复测**　原设定不变，连续录 12 趟。停止后自动按位置找弯、按经过顺序配对。核对剔除原因、驾驶差异、自然波动与诊断一致性，确认控制条件后查看能否进入单参数 A/B/A。[下一轮怎么跑](AA.md)。
- **同弯 A/B/A 调校验证**　A/A 通过后，登记一个参数的原值与试调值，分三组再跑 9 趟。工具用 A/A 自然波动核对改善幅度、另一轴侧滑、速度和固定路段用时，给出保留 B、恢复 A 或暂用 A 的建议。[录制步骤与判据](ABA.md)。
- **本车调校效果库**　确认后自动纳入完整批次，保留无改善和恶化记录。相同车型、配置、弯道和症状下，按历史表现、波动与复测误差推荐已试过的具体改法。开录前固定预测，后续按批核对。[如何查看及校准](RECOMMENDATIONS.md)。
- **整圈与多弯分析**　打开普通录像，选计时圈或连续多个弯。对照同一改法在哪些弯有效、哪些弯有代价，查看独立计时圈的变化及最值得复测的方案。[录制要求与判断方法](TRACK.md)。
- **多参数协同优化**　对照单项、组合和还原圈，找出哪些改动互相增强或抵消。查看最值得验证的两项或三项改法、各弯代价和已有联合实测支持的圈时预测。[录制与复测校准](COMBINATIONS.md)。
- **自适应调校**　选两到三个滑块的搜索范围与圈数预算。每轮只跑 3 或 4 个独立计时圈，复核后自动调整下一轮读数，判断是否值得继续。[下一轮与停止条件](ADAPTIVE.md)。
- **长时间录制与回放**　点「开始录制」，连续跑多趟，停止后打开录像。按原始帧回放、调速或逐帧查看。固定 A 后按五个三维位置点自动查找后续同弯，显示驾驶条件差异和门槛。详见[录制与复测指南](RECORDING.md)。
- **弯道复盘**　截取最近 10、15、30、60、180 或 300 秒，点选弯道，拖动曲线查同一时刻的四轮状态。点击「定位持续侧滑」对照松刹、收油和侧滑的先后。
- **推头和甩尾**　对比侧滑前后各 200 ms 的转向、横摆和速度方向，再看四轮纵滑、轮速与悬架行程。试试「样例 A → 02 左弯 → 固定为 A → 复跑 A」，看看为什么需要先分清后轮单独空转和两轮一起滑。
- **同弯对照**　先以原设定复跑，核对速度、路线、胎温和分段输入。症状复现、车身响应吻合且能定位到单个可调项时，才给出一步试调量。手动还原后复查两轴侧滑、新增的驱动轮纵滑和出弯速度。
- **这台车调多少**　在「只改调校」下选择滑块，填写 A 原值、B 试调值和实际还原值。相同改法至少三组可核对的同弯 A/B/A 后，工具可按历史中位数估计改善，列出副作用并用后续试验核对误差。选「样例 A → 01 右弯 → 固定为 A → 复跑 A」查看两种步长的[合成演示与实测方法](EFFECTS.md)。
- **调校库**　按游戏内升级后的重量、前轴配重、马力和驱动计算试调起点。参数方案和手动记录的实测对照分别保存到本地 SQLite。
- **用 AI 复盘**　可选的 MCP 服务支持 Gemini CLI 等 stdio 客户端。可让助手对照最近一次弯道与已保存的试验，说明证据和下一次只改哪一项。配置见[上手指南](QUICKSTART.md)。

调校建议针对游戏内抓地驾驶。高侧滑只能提示可能的推头或甩尾。当前规则尚未在你的游戏环境标定，不能凭一次对比断定因果。游戏不会通过这个接口发送当前调校滑块、赛道 ID 或胎面内中外温度。

## English

ForzaTuner is a local FH6 telemetry dashboard, setup calculator and corner review tool. Record a reference pass, make one manual change in the game, then compare axle slip, input differences and exit speed on a similar bend. The optional MCP server lets a compatible client inspect the same evidence.

1. Install [uv](https://docs.astral.sh/uv/). On Windows double-click `start.cmd`, or run `uv run --frozen python main.py` from this repository.
2. Open [the dashboard](http://127.0.0.1:8000). Select **EN** for English. Try **Demo A → 01 Right → Pin as A → Demo C** to see shifted braking despite identical pedal averages. Use **Demo B → Pin B for return test → Repeat A** for the three-pass check. Synthetic examples stay separate from the driving history.
3. In FH6, enable Data Out under HUD and Gameplay. Use `127.0.0.1` and UDP port `20777` on the same computer. Start driving.
4. Select a time window, choose **Review drive**, then inspect a bend. Compare an unchanged repeat before testing one setup change. Declare what changed in B, pin it, restore A in the game and capture another pass. Save a note alongside the three results. **Setups** contains your local baseline presets and recorded comparisons.

For a [same-corner A/A check](AA.md), record 12 passes with one unchanged setup. Stopping or reopening the recording pairs consecutive passages by location and arrival order. Review exclusions, control differences, variability and diagnosis agreement. Verify the course and conditions before planning a new A/B/A trial.

For [guided A/B/A validation](ABA.md), start from a qualified A/A report. Mark the actual setting before each pass in a new recording. Run at least three independent A₁ → B → A₂ groups. The report compares B with both controls and the measured A/A variation, flags costs and recommends whether to keep B, restore A or collect more evidence.

[Per-car recommendations](RECOMMENDATIONS.md) combine verified manual trials and confirmed guided batches matched by build, profile, corner and symptom. Review the exact slider readings, observed range and costs. The next recording checks a forecast frozen at its start. Open **Setups** to review or exclude an entire batch.

Use **Start recording** to keep the original datagrams locally across multiple passes. Stop, open the recording, select a complete bend and **Pin as A**. The dashboard finds later visits by five XYZ landmarks. Review the input checks separately. Playback supports frame stepping and variable speed. The rolling review window covers up to 300 seconds. See [recording and replay](RECORDING.md).

For [single-slider effects](EFFECTS.md), choose **Setup only**, enter the A and B readings, then verify the actual return value. The tool compares at least three matched triplets per exact setting change before estimating a gain. Inspect how the other axle and exit speed changed. Later trials show the error of earlier estimates. Try **Demo A → 01 Right → Pin as A → Repeat A** for a synthetic example.

Try **Demo A → 02 Left → Pin as A → Repeat A** for the inside-wheel example. [Vehicle dynamics](DYNAMICS.md) explains the two 200 ms response windows, competing causes and one-change trials.

Local baseline learning starts automatically with Data Out. Open **Car baseline** in the live view to pause before setup trials. Use a separate profile for different assists, tires and same-PI builds. At least five comparable prior bends are required to personalize the advice. [Car baselines and replay checks](LEARNING.md) explains what gets stored and how to test a recording offline.

The analysis targets grip driving in FH6. Treat suggested changes as experiments. The tool cannot read the installed setup or apply changes. See [Quick start](QUICKSTART.md) for data semantics, calibration, evidence, limitations and MCP configuration.

[Track analysis](TRACK.md) compares identical slider changes across a recorded route. Inspect the corner map, costs and missing evidence before choosing the next test. Only matched full laps with verified timing produce lap deltas.

[Slider combinations](COMBINATIONS.md) compares two or three changes against both baseline laps and the fastest simpler setup. Check interactions and costs at each turn. Joint lap forecasts require a dedicated combination test and are checked against subsequent batches.

[Adaptive tuning](ADAPTIVE.md) selects the next readings within your chosen limits. Run three or four timed laps per round. Review corner costs, repeatability and remaining lap budget before continuing or stopping.

### Checks

```bash
uv run --frozen python -m unittest discover -v
```

Tests use independent packet offsets, synthetic driving windows, a loopback UDP receiver and temporary databases. Public recordings were also replayed locally. Windows and live-game tuning gains still require verification.

### Sources and credits

- [FH6 Data Out specification](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation)
- [Community FH6 recording notes](https://github.com/Tautellini/ForzaTuningAdvisor/blob/main/Docs/forza-data-format.md)
- The bundled names use the [FH5](https://github.com/tphshins/fh5idlist) and [FH4](https://github.com/addidotlol/FH4-Car-ID-List) community ordinal lists. Some FH6 labels may be missing or outdated. Comparisons use identifiers.
