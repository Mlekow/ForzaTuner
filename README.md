# ForzaTuner · Forza Horizon 6

[中文](#中文) · [English](#english) · [Quick start & calibration](QUICKSTART.md)

## 中文

在同一个弯道试一项调整，看前后轴侧滑、踏板输入和出弯速度有什么变化。ForzaTuner 在本机接收 FH6 的 Data Out，提供中英文仪表盘、本地规则分析和可选的 MCP 工具。游戏设置由玩家手动应用。

### 开始使用

安装 [uv](https://docs.astral.sh/uv/) 后，在 Windows 双击 `start.cmd`，或在项目根目录执行以下命令。

```powershell
uv run --frozen python main.py
```

打开 [本机仪表盘](http://127.0.0.1:8000)。首次运行可能需要下载 Python 和依赖。图表、字体和分析均可在依赖安装完成后离线使用。

- **先试样例**　打开「样例 A」，选 01 右弯并固定为 A。切换「样例 B」的同一右弯，查看差值。样例由程序合成，独立于实测数据和历史库。
- **接入游戏**　在「设置 → HUD 和游戏玩法」开启 Data Out。同机填 `127.0.0.1`、UDP 端口 `20777`，开始驾驶。无需预先运行管理员脚本。
- **弯道复盘**　截取最近 10、15、30 或 60 秒，点选弯道，拖动曲线查同一时刻的四轮状态。固定一次完整通过，改一项后再跑，点击「复盘实测」。比较结果会提示输入、速度和胎温差异。
- **调校库**　按游戏内升级后的重量、前轴配重、马力和驱动计算试调起点。参数方案和手动记录的实测对照分别保存到本地 SQLite。
- **用 AI 复盘**　可选的 MCP 服务支持 Gemini CLI 等 stdio 客户端。可让助手对照最近一次弯道与已保存的试验，说明证据和下一次只改哪一项。配置见[上手指南](QUICKSTART.md)。

调校建议针对游戏内抓地驾驶。高侧滑只能提示可能的推头或甩尾。当前规则尚未在你的游戏环境标定，不能凭一次对比断定因果。游戏不会通过这个接口发送当前调校滑块、赛道 ID 或胎面内中外温度。

## English

ForzaTuner is a local FH6 telemetry dashboard, setup calculator and corner review tool. Record a reference pass, make one manual change in the game, then compare axle slip, input differences and exit speed on a similar bend. The optional MCP server lets a compatible client inspect the same evidence.

1. Install [uv](https://docs.astral.sh/uv/). On Windows double-click `start.cmd`, or run `uv run --frozen python main.py` from this repository.
2. Open [the dashboard](http://127.0.0.1:8000). Select **EN** for English. Try **Demo A → 01 Right → Pin as A → Demo B**. Synthetic examples stay separate from the driving history.
3. In FH6, enable Data Out under HUD and Gameplay. Use `127.0.0.1` and UDP port `20777` on the same computer. Start driving.
4. Select a time window, choose **Review drive**, then inspect a bend. Capture a repeat pass to compare and save a note about the actual change. **Setups** contains your local baseline presets and recorded comparisons.

The analysis targets grip driving in FH6. Treat suggested changes as experiments. The tool cannot read the installed setup or apply changes. See [Quick start](QUICKSTART.md) for data semantics, calibration, evidence, limitations and MCP configuration.

### Checks

```bash
uv run --frozen python -m unittest discover -v
```

Tests use independent packet offsets, synthetic driving windows, a loopback UDP receiver and temporary databases. Windows and live-game calibration are separate checks.

### Sources and credits

- [FH6 Data Out specification](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation)
- [Community FH6 recording notes](https://github.com/Tautellini/ForzaTuningAdvisor/blob/main/Docs/forza-data-format.md)
- The bundled names use the [FH5](https://github.com/tphshins/fh5idlist) and [FH4](https://github.com/addidotlol/FH4-Car-ID-List) community ordinal lists. Some FH6 labels may be missing or outdated. Comparisons use identifiers.
