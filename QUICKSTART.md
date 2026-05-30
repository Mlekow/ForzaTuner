# ForzaTuner 快速上手指南 / Quick Start Guide

[English](#english) | [中文](#中文)

---

<a id="english"></a>
## English

> **Goal**: Get real-time telemetry + AI tuning suggestions running in under 10 minutes.

> **Disclaimer**: This tool has been specially adapted and optimized for **Forza Horizon 6**. Other versions of Forza Horizon or Forza Motorsport have not been tested and may not work properly.

### Prerequisites
| Requirement | Description |
|------|------|
| Forza Horizon 6 | Installed and running |
| Python 3.11+ | Verify with `python --version` |
| uv | Installed (verify with `uv --version`) |
| Gemini CLI | Installed and logged in |

### Step 1: Windows Setup (Once only)
FH6 is a UWP app and **cannot** send UDP packets to `127.0.0.1` by default. You need to unlock this as Administrator:
```powershell
# Right-click PowerShell -> Run as Administrator
cd C:\Users\Mlekow\Documents\repos\ForzaTuner
.\scripts\loopback_fix.ps1
```
A green success message indicates it worked. You only need to run this once (or after a Windows reinstall).

### Step 2: Configure Game Data Out
In **Forza Horizon 6**:
1. Open **Settings** (ESC menu)
2. Go to **HUD and Gameplay**
3. Find the **Data Out** section:
   | Option | Value |
   |------|-----|
   | Data Out | On |
   | IP Address | `127.0.0.1` |
   | Port | `20777` |
   | Packet Format | Car Dash (if available) |
4. Save and exit settings.

### Step 3: Start ForzaTuner
```bash
cd C:\Users\Mlekow\Documents\repos\ForzaTuner
uv run uvicorn src.api.server:app --host 0.0.0.0 --port 8000
```
When you see `Application startup complete`, open your browser to **http://localhost:8000**

### Step 4: Web Dashboard
- **Live Dashboard**: Drive in-game, the connection status turns green, and data updates in real-time.
- **Tuning Calculator**: Enter car specs -> click "Calculate Tune" -> get complete spring/damper/ARB/alignment recommendations.
- **Handling Analysis**: Do a few laps -> click "Start Analysis" -> automatically diagnose handling issues with specific adjustment values.
- **Tune History**: All saved tunes, searchable by car name.

### Step 5: Gemini CLI AI Assistant
> **MCP is pre-configured** ✅ (The `forza-tuner` service is added to `~/.gemini/settings.json`)

Open a new terminal and type:
```bash
gemini
```
**Example Prompts**:
- "I'm doing some laps right now, check my telemetry data for any issues."
- "Calculate a track tune for a 3150 lbs, 52% front weight, 640 hp RWD car."
- "My car feels unstable in the rear during cornering, analyze it."

### Troubleshooting
| Issue | Solution |
|------|---------|
| Dashboard says "Not connected" | 1) Run loopback_fix.ps1 as Admin. 2) Check game Data Out settings. |
| Gemini can't find forza tools | Restart Gemini CLI. |
| Packet size warning | Normal. FH5=324 bytes, FH6=331 bytes. Both are supported. |

---

<a id="中文"></a>
## 中文

> **目标**: 10 分钟内让实时遥测 + AI 调校建议全部跑起来

> **免责声明**：本工具已专门针对 **Forza Horizon 6 (极限竞速：地平线 6)** 进行了适配和优化，未在其他版本的极限竞速系列游戏中进行过测试，可能无法完全正常工作。

### 前置条件
| 需要 | 说明 |
|------|------|
| Forza Horizon 6 | 已安装并可正常运行 |
| Python 3.11+ | `python --version` 确认 |
| uv | 已安装（`uv --version` 确认） |
| Gemini CLI | 已安装并登录 |

### 第一步：首次 Windows 设置（仅一次）
FH6 是 UWP 应用，默认**不能**向 `127.0.0.1` 发 UDP 包。需要以管理员解锁：
```powershell
# 右键 PowerShell -> 以管理员身份运行
cd C:\Users\Mlekow\Documents\repos\ForzaTuner
.\scripts\loopback_fix.ps1
```
看到绿色提示即成功。重装系统后需要重新运行一次。

### 第二步：配置游戏 Data Out
在 **Forza Horizon 6** 游戏内：
1. 打开 **设置**（ESC 菜单）
2. 进入 **HUD 和游戏玩法**
3. 找到 **Data Out** 区域设置：
   | 选项 | 值 |
   |------|-----|
   | Data Out | 开启 |
   | IP 地址 | `127.0.0.1` |
   | 端口 | `20777` |
   | 数据包格式 | Car Dash（如有） |
4. 保存并退出菜单

### 第三步：启动 ForzaTuner
```bash
cd C:\Users\Mlekow\Documents\repos\ForzaTuner
uv run uvicorn src.api.server:app --host 0.0.0.0 --port 8000
```
看到 `Application startup complete` 后，打开浏览器访问 **http://localhost:8000**

### 第四步：使用 Web 仪表盘
- **实时仪表盘**：进入游戏开始驾驶，右上角连接状态变绿，数据实时更新。
- **调校计算**：输入车辆参数 → 点「计算调校」→ 获得完整建议。
- **行为分析**：跑几圈后点「开始分析」，自动诊断问题并给出具体调整数值。
- **调校历史**：所有保存的调校方案，支持按车辆名称搜索。

### 第五步：Gemini CLI AI 助手
> **MCP 已自动配置好** ✅ (`~/.gemini/settings.json` 中已添加 `forza-tuner` 服务)

打开新终端直接输入：
```bash
gemini
```
**对话示例**：
- "我现在在跑圈，帮我看看遥测数据有没有问题"
- "我有一台 3150 磅、52% 前置的后驱车，帮我算赛道调校"
- "我刚才跑了几圈，感觉过弯时车尾不稳定，分析一下"

### 故障排查
| 问题 | 解决方法 |
|------|---------|
| 仪表盘显示「未连接游戏」 | 1) 确认管理员运行了 loopback_fix.ps1 2) 检查游戏内 Data Out 设置 |
| Gemini 找不到 forza 工具 | 重启 Gemini CLI |
| 数据包大小警告 | 正常，FH5=324字节 FH6=331字节，两者都支持 |
