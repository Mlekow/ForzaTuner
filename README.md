# ForzaTuner 🏎

[English](#english) | [中文](#中文)

---

<a id="english"></a>
## English

**Forza Horizon 6 AI Tuning Assistant** — Real-time telemetry dashboard + Physics engine + Gemini CLI (MCP) intelligent tuning suggestions.

> **Disclaimer**: This tool has been specially adapted and optimized for **Forza Horizon 6**. Other versions of Forza Horizon or Forza Motorsport have not been tested and may not work properly.

### Features
- 📊 **Real-time Dashboard** — Receives FH6 UDP telemetry data, visualizing suspension travel, tire temperature, G-forces, driving inputs, and lap times.
- 🔧 **Tuning Calculator** — Calculates spring rates, dampers, anti-roll bars, alignment, and differential based on physics formulas.
- 📈 **Handling Analysis** — Automatically diagnoses understeer/oversteer, tire overheating, and abnormal suspension travel.
- 🤖 **AI Assistant (Gemini CLI MCP)** — Gemini uses MCP tools to read real-time telemetry and provide tuning suggestions.
- 🗂 **Tune History** — Save/Query tuning setups locally with SQLite.

### Quick Start

#### 1. Requirements
Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/)
```bash
# Install dependencies (first run)
uv sync
```

#### 2. Unlock UDP Loopback (Required, once only)
FH6 is a Windows UWP app and cannot send data to 127.0.0.1 by default:
```powershell
# Run PowerShell as Administrator
.\scripts\loopback_fix.ps1
```

#### 3. Configure In-Game Data Out
In FH6 game:
1. Go to **Settings → HUD and Gameplay**
2. Find **Data Out**, turn it on.
3. **IP Address**: `127.0.0.1`
4. **Port**: `20777`

#### 4. Start ForzaTuner
```bash
uv run uvicorn src.api.server:app --host 0.0.0.0 --port 8000
```
Open browser at **http://localhost:8000**

### Gemini CLI MCP Configuration
To allow Gemini CLI to call ForzaTuner tools via MCP:

#### Edit `~/.gemini/settings.json`
```json
{
  "mcpServers": {
    "forza-tuner": {
      "command": "uv",
      "args": ["run", "python", "src/mcp/server.py"],
      "cwd": "C:\\Users\\Mlekow\\Documents\\repos\\ForzaTuner"
    }
  }
}
```

#### Usage
```bash
gemini
# Then ask directly:
# > My car understeers in high-speed corners, analyze it for me
# > Calculate a track tune for a 3500 lb RWD car
# > How is the tire temperature now? Any overheating?
```

Gemini will automatically invoke these MCP tools:
| Tool | Purpose |
|------|------|
| `get_live_telemetry` | Get current real-time telemetry snapshot |
| `calculate_baseline_tune` | Calculate tuning based on car specs |
| `analyze_handling` | Analyze handling issues in the last N seconds |
| `get_suspension_status` | Check current suspension travel status |
| `save_tune_to_history` | Save tuning setup |
| `get_tune_history` | Query tuning history |

### Tuning Formulas Reference
#### Spring Rate
`K = (Hz^2 x Axle Weight) / 19.56   (lb/in)`
Target Frequency: Track 2.8/3.0 Hz · Drift 3.2/2.6 Hz · Rally 2.0/2.2 Hz

#### Dampers
`Front Rebound = 19 x Front Axle Weight % + 0.5`
`Rear Rebound = 19 x Rear Axle Weight % + 1.0`
`Bump = Rebound x 0.65`

### Notes
- FH6 UDP packet size is **331 bytes** (includes tire wear fields), compatible with old 324-byte format.
- Data starts arriving about 1-2 seconds after connecting to FH6.
- MCP Server and API Server run independently and can be used simultaneously.

### Credits
Special thanks to the Forza community for the Car Ordinal mappings used in the telemetry database:
- [tphshins/fh5idlist](https://github.com/tphshins/fh5idlist)
- [addidotlol/FH4-Car-ID-List](https://github.com/addidotlol/FH4-Car-ID-List)
---

<a id="中文"></a>
## 中文

**Forza Horizon 6 AI 辅助调校工具** — 实时遥测仪表盘 + 物理计算引擎 + Gemini CLI (MCP) 智能调校建议

> **免责声明**：本工具已专门针对 **Forza Horizon 6 (极限竞速：地平线 6)** 进行了适配和优化，未在其他版本的极限竞速系列游戏中进行过测试，可能无法完全正常工作。

### 功能
- 📊 **实时仪表盘** — 接收 FH6 UDP 遥测数据，可视化悬架行程、轮胎温度、G力、驾驶输入、圈速
- 🔧 **调校计算器** — 基于物理公式计算弹簧刚度、减震器、防倾杆、定位角、差速器
- 📈 **行为分析** — 自动诊断转向不足/过度、轮胎过热、悬架行程异常
- 🤖 **AI 助手 (Gemini CLI MCP)** — Gemini 通过 MCP 工具实时读取遥测并给出调校建议
- 🗂 **调校历史** — SQLite 本地保存/查询调校方案

### 快速开始

#### 1. 环境准备
需要 Python 3.11+ 和 [uv](https://docs.astral.sh/uv/)
```bash
# 安装依赖（首次运行）
uv sync
```

#### 2. 解除 UDP 回环限制（必须，仅首次）
FH6 是 Windows UWP 应用，默认无法向 127.0.0.1 发送数据：
```powershell
# 以管理员身份运行 PowerShell
.\scripts\loopback_fix.ps1
```

#### 3. 配置游戏 Data Out
在 FH6 游戏中：
1. 进入 **设置 → HUD 和游戏玩法**
2. 找到 **Data Out**，开启
3. **IP 地址**: `127.0.0.1`
4. **端口**: `20777`

#### 4. 启动 ForzaTuner
```bash
uv run uvicorn src.api.server:app --host 0.0.0.0 --port 8000
```
打开浏览器访问 **http://localhost:8000**

### Gemini CLI MCP 配置
让 Gemini CLI 通过 MCP 调用 ForzaTuner 工具：

#### 编辑 `~/.gemini/settings.json`
```json
{
  "mcpServers": {
    "forza-tuner": {
      "command": "uv",
      "args": ["run", "python", "src/mcp/server.py"],
      "cwd": "C:\\Users\\Mlekow\\Documents\\repos\\ForzaTuner"
    }
  }
}
```

#### 使用方式
```bash
gemini
# 然后直接提问：
# > 我的车在高速弯道转向不足，帮我分析一下
# > 帮我计算一台3500磅后驱车的赛道调校
# > 现在轮胎温度如何？有没有过热？
```

Gemini 会自动调用以下 MCP 工具：
| 工具 | 用途 |
|------|------|
| `get_live_telemetry` | 获取当前实时遥测快照 |
| `calculate_baseline_tune` | 根据车辆参数计算调校 |
| `analyze_handling` | 分析最近 N 秒行为问题 |
| `get_suspension_status` | 查看当前悬架行程状态 |
| `save_tune_to_history` | 保存调校方案 |
| `get_tune_history` | 查询历史调校 |

### 调校公式参考
#### 弹簧刚度
`K = (Hz^2 x 轴重) / 19.56   (lb/in)`
目标频率：赛道 2.8/3.0 Hz · 漂移 3.2/2.6 Hz · 拉力 2.0/2.2 Hz

#### 减震器回弹
`前回弹 = 19 x 前轴重量% + 0.5`
`后回弹 = 19 x 后轴重量% + 1.0`
`压缩   = 回弹 x 0.65`

### 注意事项
- FH6 的 UDP 包大小为 **331 字节**（含轮胎磨损字段），兼容 324 字节旧格式
- 首次连接 FH6 后约 1-2 秒开始收到数据
- MCP Server 和 API Server 独立运行，可同时使用

### 致谢
特别感谢 Forza 社区提供的车辆 ID（Car Ordinal）映射数据：
- [tphshins/fh5idlist](https://github.com/tphshins/fh5idlist)
- [addidotlol/FH4-Car-ID-List](https://github.com/addidotlol/FH4-Car-ID-List)
