# 顶趣无人机自动驾驶

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)
![Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-lightgrey.svg)

**简体中文** | [English](README.en.md)

挂机完成 GTA 6“顶趣无人机”（Top Fun Drones）的全部 42 场竞速，用于获取 **Top Fun** 奖杯，并完成总完成度 100% 中的无人机部分。程序在电脑上通过 [chiaki-ng](https://github.com/streetpea/chiaki-ng) 串流读取 PS5 画面，用虚拟手柄操作。整个过程也可以交给 AI agent 安装、启动和看管。

![遥测台回放：罪恶海滩 1 飞行片段](docs/images/replay.zh.webp)

<p align="center"><sub>遥测台回放：罪恶海滩 1 飞行片段，原速播放。本圈成绩 1:27.682，标准时间 1:30</sub></p>

> [!WARNING]
> 非官方项目，仅用于故事模式。使用自动化脚本可能违反游戏和主机平台的服务条款，使用前请阅读[免责声明](docs/disclaimer.md)。

## 它能完成什么

| 目标 | 游戏要求 | 程序的做法 |
|---|---|---|
| Top Fun 奖杯 | 14 个地点各赢 1 场 | 每个地点先飞第 1 场，达到标准时间即可 |
| 总完成度中的无人机部分 | 每个地点的第 1、2 场达到标准时间，第 3 场完赛 | 依次飞完三场，未通过自动重试 |

启动之后，程序会自行处理：

- **选场和重试**：打开选场页、起飞、过环，未达标则重新开始，通过后进入下一场。
- **前往下一个地点**：用游戏内的手机叫车，跳过车程，下车后步行到面包车旁，支付报名费并打开选场页。
- **自动学习**：每圈结束后修正圆环位置，记录碰撞点，调整下一圈的路线。仓库附带全部 42 场的赛道档案，不需要从零开始。
- **异常处理**：遇到无法识别的画面会停止并保存截图。付款结果无法确认时不会重复支付。
- **进度和回放**：进度自动保存，可随时中断。遥测台可以查看实时轨迹、历史圈次和逐段用时。

## 需要多久

目前仍是早期版本，**请按长时间挂机来安排**。42 场均已在 PS5 真机上通过，但不保证每场都能很快达标。

使用仓库附带的档案重新测试，每场最多飞 10 次，目前测了 13 场，通过 9 场。其中飞行次数最多的 5 个地点通过 8/10，其余地点通过 1/3。

- 每次尝试约 2 分钟。上述测试中，通过的场次用时 2～10 分钟，中位数约 5 分钟。
- 未通过的 4 场各飞了 18～24 分钟仍未达标，需要继续重试。
- 时间主要花在碰撞后的重飞上。完整数据见[测试结果](docs/results.md)。

## 环境要求

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10 或 11 |
| Python | 3.13 |
| 串流 | chiaki-ng，已与 PS5 配对，分辨率 720p，按键映射保持默认 |
| 手柄驱动 | [ViGEmBus](https://github.com/nefarius/ViGEmBus) |
| 文字识别 | Windows 简体中文 OCR 组件 |
| 游戏 | PS5 版，故事模式中已解锁“顶趣无人机” |

自动换地点依靠 OCR 识别中文菜单，需要将游戏语言设为简体中文。比赛部分只识别图标和数字，见[常见疑问](#常见疑问)。

## 安装

```powershell
git clone https://github.com/dzh200311/topfun-drones-autopilot.git
cd topfun-drones-autopilot
pip install -r requirements.txt
```

安装 `vgamepad` 时会弹出 ViGEmBus 的安装程序，按提示完成即可。

如果系统没有简体中文 OCR 组件，请在管理员 PowerShell 中安装：

```powershell
Add-WindowsCapability -Online -Name "Language.OCR~~~zh-CN~0.0.1.0"
```

### 交给 AI agent

将以下提示词发给 Claude Code、Codex 等编程 agent，由它完成安装，并在你同意后启动和看管：

```text
帮我安装并配置 https://github.com/dzh200311/topfun-drones-autopilot 。
先阅读仓库中的 AGENTS.md，再检查 Python、chiaki-ng、ViGEmBus 和简体中文 OCR 是否就绪。
缺少的组件列出来，经我确认后再安装。
完成后运行 python run.py --look 检查画面识别，把结果告诉我。未经我同意不要开始飞行。
开始后定期查看进度，停下时按文档处理，处理不了再问我。
```

## 快速开始

1. 用 chiaki-ng 连接 PS5，进入故事模式并手动存档。断开电脑上的实体手柄。
2. 走到任意地点的面包车旁，打开选场页。
3. 检查画面识别。该命令不会发送任何按键：

   ```powershell
   python run.py --look
   ```

4. 开始飞行，地点可以用中文名或英文代号：

   ```powershell
   python run.py 鹿皮沼泽
   ```

按 **F8** 随时停止。

常用命令：

| 命令 | 说明 |
|---|---|
| `python run.py 沃森湾 --go` | 先乘车前往沃森湾，再开始比赛 |
| `python run.py 沃森湾 --all` | 从沃森湾开始，依次完成所有地点 |
| `python run.py 沃森湾 --race 2 --tries 20` | 只飞第 2 场，最多 20 次 |
| `python run.py --list` | 查看 42 场的进度 |

换地点会消耗游戏内货币。全部参数、费用和道尔顿岛的注意事项见[使用说明](docs/usage.md)。

## 遥测台

```powershell
python viz/server.py --open
```

默认地址为 <http://127.0.0.1:8777/>，仅限本机访问。右上角可切换语言。

![单场页面：轨迹、碰撞点、读数和逐段用时](docs/images/dashboard.zh.png)

<details>
<summary>总览页面</summary>

![总览页面：42 场的成绩和飞行时间轴](docs/images/overview.zh.png)

</details>

## 赛道

下图为 42 场的俯视图，白点为起点，数字依次为场次、标准时间和圆环数量。

![42 场赛道俯视图](docs/images/courses.zh.png)

## 工作原理

```mermaid
flowchart LR
    PS5 -->|串流| C[chiaki-ng]
    C -->|画面、声音、震动| V[识别圆环、罗盘、计时和碰撞]
    V --> E[估计位置和速度]
    P[(赛道档案)] --> N[路径规划]
    E --> N
    N -->|虚拟手柄| C
    E -->|每圈结束后更新| P
```

比赛菜单通过按键图标和数字识别，换地点时的手机和活动列表通过 OCR 识别，两者都用键盘消息操作。飞行阶段以画面识别为主，声音和手柄震动用于判断过环和碰撞。

## 常见疑问

**会修改游戏或存档吗？** 不会。程序只读取串流的画面和声音，并发送手柄和键盘输入。需要自己的 PS5 和正版游戏，不提供也不需要任何游戏文件。

**支持 PC 版吗？** 不支持，目前只针对 PS5 串流画面开发和测试。

**游戏是英文界面可以用吗？** 比赛部分识别的是图标和数字，计时读数和结算画面已用英文版录像核对，但没有在英文版真机上运行过。自动换地点只支持简体中文，英文界面下需要自己走到面包车旁打开选场页。

**挂机时电脑能做别的事吗？** 可以遮挡 chiaki-ng 窗口，但不能最小化。飞行时会占用多个 CPU 核心，同时运行大型程序会影响成绩。

## 后续计划

- 减少碰撞，降低每场所需的重试次数
- 在真机上验证前往道尔顿岛和安柏西亚的自动路线
- 自动换地点支持英文界面（欢迎在 issue 中提供叫车、活动列表页面的截图）

## 文档

| 文档 | 内容 |
|---|---|
| [使用说明](docs/usage.md) | 命令行参数、chiaki-ng 设置、换地点、停止方式 |
| [常见问题](docs/troubleshooting.md) | 报错信息和处理方法 |
| [测试结果](docs/results.md) | 42 场的成绩和重飞测试 |
| [免责声明](docs/disclaimer.md) | 服务条款风险、数据来源 |
| [AGENTS.md](AGENTS.md) | 供 AI agent 使用的操作说明（英文） |
| [更新日志](CHANGELOG.md) | 版本变更 |

## 开发

```powershell
python run_tests.py
```

测试使用录制好的飞行数据，不需要 PS5，约 1 分钟完成。

| 目录 | 内容 |
|---|---|
| `topfun/` | 识别、规划、控制、菜单操作 |
| `viz/` | 遥测台 |
| `data/profiles/` | 赛道档案 |
| `tests/` | 离线测试及录制数据 |

提交问题时请附上控制台输出，以及 `data/menu/` 中对应的截图。

## 许可证

代码以 [MIT 许可证](LICENSE)发布。游戏名称、商标及 `topfun/` 中用于识别的游戏图标归各自权利人所有，不在许可范围内。
