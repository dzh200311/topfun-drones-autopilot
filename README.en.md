# Top Fun Drones Autopilot

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)
![Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-lightgrey.svg)

[简体中文](README.md) | **English**

Completes all 42 Top Fun Drones races in GTA 6 while you are away, for the **Top Fun** trophy and the drone part of 100% completion. The program runs on a PC, reads the PS5 screen through [chiaki-ng](https://github.com/streetpea/chiaki-ng) and plays with a virtual controller. An AI agent can install, start and supervise it for you.

![Dashboard replay of a Vice Beach 1 lap](docs/images/replay.en.webp)

<p align="center"><sub>Dashboard replay: part of a Vice Beach 1 lap at real-time speed. Lap time 1:27.682, par 1:30</sub></p>

> [!WARNING]
> Unofficial project, for story mode only. Automation scripts may violate the terms of service of the game and the console platform. Read the [disclaimer](docs/disclaimer.en.md) before use.

## What it completes

| Goal | Requirement in the game | What the program does |
|---|---|---|
| Top Fun trophy | Win one race at each of the 14 locations | Flies race 1 at each location until it beats the par time |
| Drone part of 100% completion | Beat par in races 1 and 2 at each location, finish race 3 | Flies all three in order and retries until they pass |

Once started, it handles:

- **Racing and retrying**: opens the race list, takes off, flies the rings, restarts when par is missed and moves on after a pass.
- **Travelling to the next location**: calls a ride with the in-game phone, skips the drive, walks to the van, pays the entry fee and opens the race list.
- **Learning**: after every lap it corrects ring positions, records collisions and adjusts the next line. Profiles for all 42 races are included, so it does not start from zero.
- **Problems**: stops and saves a screenshot when it does not recognise a screen. It never repeats a payment it cannot confirm.
- **Progress and replay**: progress is saved, so it can be interrupted at any time. The dashboard shows live tracks, past laps and per-leg timing.

## How long it takes

This is an early version. **Plan for long unattended sessions.** All 42 races have been passed on a real PS5, but not every race passes quickly.

In a re-fly test starting from the shipped profiles, with up to 10 tries per race, 9 of the 13 races tested so far passed: 8 of 10 at the five most-flown locations and 1 of 3 elsewhere.

- One try takes about 2 minutes. In this test, the races that passed took 2 to 10 minutes, with a median of about 5.
- The 4 races that did not pass were flown for 18 to 24 minutes each and need more tries.
- Most of the time goes into flying again after collisions. See [test results](docs/results.en.md) for the full data.

## Requirements

| Item | Requirement |
|---|---|
| Operating system | Windows 10 or 11 |
| Python | 3.13 |
| Streaming | chiaki-ng, paired with the PS5, 720p, default key bindings |
| Controller driver | [ViGEmBus](https://github.com/nefarius/ViGEmBus) |
| Text recognition | Windows OCR component for Simplified Chinese |
| Game | PS5 version, with Top Fun Drones unlocked in story mode |

Automatic travel reads Chinese menus by OCR and needs the game language set to **Simplified Chinese**. Racing relies only on icons and digits; see the [FAQ](#faq).

## Installation

```powershell
git clone https://github.com/dzh200311/topfun-drones-autopilot.git
cd topfun-drones-autopilot
pip install -r requirements.txt
```

Installing `vgamepad` opens the ViGEmBus installer. Follow its prompts.

If the Simplified Chinese OCR component is missing, install it from an administrator PowerShell:

```powershell
Add-WindowsCapability -Online -Name "Language.OCR~~~zh-CN~0.0.1.0"
```

### Handing it to an AI agent

Give this prompt to a coding agent such as Claude Code or Codex. It installs the program and, once you agree, starts and supervises it:

```text
Install and configure https://github.com/dzh200311/topfun-drones-autopilot for me.
Read AGENTS.md in the repository first, then check that Python, chiaki-ng, ViGEmBus and the Simplified Chinese OCR component are ready.
List anything that is missing and wait for my confirmation before installing it.
Then run python run.py --look to check screen recognition and report the result. Do not start flying without my approval.
Once it is running, check progress regularly. When it stops, follow the documentation, and ask me only if that does not solve it.
```

## Quick start

1. Connect to the PS5 with chiaki-ng, load story mode and save the game manually. Disconnect any physical controller from the PC.
2. Walk to the van at any location and open the race list.
3. Check screen recognition. This command sends no input:

   ```powershell
   python run.py --look
   ```

4. Start flying. Locations can be given by English name or site code:

   ```powershell
   python run.py "Buckskin Swamp"
   ```

Press **F8** to stop at any time.

Common commands:

| Command | Description |
|---|---|
| `python run.py "Watson Bay" --go` | Ride to Watson Bay, then start racing |
| `python run.py "Watson Bay" --all` | Start at Watson Bay and work through every location |
| `python run.py "Watson Bay" --race 2 --tries 20` | Fly race 2 only, up to 20 tries |
| `python run.py --list` | Show progress for all 42 races |

Travelling costs in-game money. See the [usage guide](docs/usage.en.md) for all options, costs and notes on Dalton Island.

## Dashboard

```powershell
python viz/server.py --open
```

The default address is <http://127.0.0.1:8777/>, reachable from this PC only. Switch the language at the top right.

![Race page: tracks, collisions, readouts and per-leg timing](docs/images/dashboard.en.png)

<details>
<summary>Overview page</summary>

![Overview page: results for all 42 races and a flight timeline](docs/images/overview.en.png)

</details>

## Courses

Top view of all 42 races. The white dot marks the start; the figures are race number, par time and number of rings.

![Top view of the 42 courses](docs/images/courses.en.png)

## How it works

```mermaid
flowchart LR
    PS5 -->|stream| C[chiaki-ng]
    C -->|video, audio, rumble| V[Detect rings, compass, timer, collisions]
    V --> E[Estimate position and speed]
    P[(Course profile)] --> N[Path planning]
    E --> N
    N -->|virtual controller| C
    E -->|update after each lap| P
```

Race menus are recognised by button icons and digits. The phone and the activity list, used for automatic travel, are read by OCR. Both are operated with keyboard messages. Flight relies mainly on image recognition; audio and controller rumble are used to detect ring passes and collisions.

## FAQ

**Does it modify the game or the save?** No. It reads the video and audio of the stream and sends controller and keyboard input. You need your own PS5 and a legitimate copy of the game. No game files are provided or required.

**Does it work with a PC version?** No. It has only been developed and tested with a PS5 stream.

**Does it work with the game in English?** Racing reads icons and digits. Timer readings and the finish screen have been checked against recordings of the English version, but the program has not been run on a console set to English. Automatic travel supports Simplified Chinese only; in English, walk to the van and open the race list yourself.

**Can I use the PC in the meantime?** Other windows may cover chiaki-ng, but it must not be minimised. Flying uses several CPU cores, and running heavy programs at the same time makes results worse.

## Roadmap

- Fewer collisions and fewer retries per race
- Verify the automatic routes to Dalton Island and Ambrosia on a real PS5
- Automatic travel with the game in English (screenshots of the ride and activity-list pages are welcome in an issue)

## Documentation

| Document | Contents |
|---|---|
| [Usage guide](docs/usage.en.md) | Command-line options, chiaki-ng settings, travel, stopping |
| [Troubleshooting](docs/troubleshooting.en.md) | Error messages and fixes |
| [Test results](docs/results.en.md) | Times for all 42 races and the re-fly test |
| [Disclaimer](docs/disclaimer.en.md) | Terms-of-service risk, data sources |
| [AGENTS.md](AGENTS.md) | Operating instructions for AI agents |
| [Changelog](CHANGELOG.md) | Version history (Chinese and English) |

## Development

```powershell
python run_tests.py
```

The tests run on recorded flight data, need no PS5 and take about a minute.

| Path | Contents |
|---|---|
| `topfun/` | Recognition, planning, control, menu handling |
| `viz/` | Dashboard |
| `data/profiles/` | Course profiles |
| `tests/` | Offline tests and recorded data |

Code comments are in Chinese. When reporting a problem, include the console output and the matching screenshot from `data/menu/`.

## License

The code is released under the [MIT License](LICENSE). Game names, trademarks and the game icons in `topfun/` used for recognition belong to their respective owners and are not covered by it.
