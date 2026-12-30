# AGENTS.md

Operating instructions for AI agents working in this repository. User documentation is in `README.en.md` and `docs/*.en.md`.

## Project

An autopilot for the Top Fun Drones races in GTA 6 story mode. It reads a chiaki-ng window that streams from a PS5, and sends input through a virtual controller and window messages. It runs against the user's live game and save, so every flight has real side effects.

- Windows 10/11 and Python 3.13 only.
- Automatic travel (`--go`, `--all`) needs the game in Simplified Chinese, because it reads menu text by OCR. Racing reads only icons and digits; it has not been run on a console set to another language.
- Console output is Chinese or English (`--lang zh|en`). Code comments are in Chinese.

## Safety rules

Never:

- confirm on a save-game screen, choose New Game, or overwrite or delete a save;
- quit the game, turn off the PS5 or disconnect the stream, unless the user asks;
- run the program in GTA Online;
- walk the character into water;
- change the user's game settings;
- upload screenshots, recordings or anything under `data/`.

Ask the user first before:

- installing packages, drivers or Windows components;
- the first flight of a session. Point the user to `docs/disclaimer.en.md` and suggest a manual save;
- using `--go` or `--all`, which spend in-game money (ride $60-200, first entry $250 per location, ferry $50).

If a payment cannot be confirmed, stop. Do not repeat it.

## Setup

1. `python --version` must report 3.13.
2. `pip install -r requirements.txt`. Installing `vgamepad` opens the ViGEmBus driver installer, which the user has to complete.
3. Check the OCR component. From an administrator PowerShell:
   `Get-WindowsCapability -Online -Name "Language.OCR*zh-CN*"`.
   If its state is not `Installed`, run
   `Add-WindowsCapability -Online -Name "Language.OCR~~~zh-CN~0.0.1.0"`.
4. chiaki-ng is connected to the PS5 at 720p, uses default key bindings and is not minimised. No physical controller is attached to the PC.
5. `python run_tests.py` passes. It needs no PS5 and takes about a minute.
6. `python run.py --look` recognises the current screen. It sends no input and prints the path of a screenshot. Open the screenshot and check it.

Do not start a flight until step 6 gives a sensible result.

## Running

| Situation | Command |
|---|---|
| Race list is open at the van | `python run.py <site>` |
| Character is at the roadside | `python run.py <site> --go` |
| All locations, starting here | `python run.py <site> --all` |
| Progress | `python run.py --list` |

Site codes: `hamlet watson capri buckskin balsero downtown dalton vicebeach waning ambrosia gellhorn draper moreau millport`. All options are listed in `docs/usage.en.md`.

A run takes minutes to hours. Run it in the background with unbuffered output:

```powershell
$env:PYTHONUTF8 = "1"; python -u run.py watson --lang en *> run.log
```

Flying uses several CPU cores. Do not run other heavy work at the same time; slower control loops cause collisions.

The automatic routes to Dalton Island (ferry) and Ambrosia (bridge) have not been verified on a real PS5. Watch them through screenshots every few seconds and create `data/stop` if the character leaves the route.

### Monitoring

- `run.log`: one line per try with result, rings passed, time and par.
- `data/live.json`: course, current ring and timer, updated continuously in flight. If it is minutes old, the program is travelling or has stopped.
- `python viz/server.py`: dashboard at http://127.0.0.1:8777/.

Report a race as passed only when the console says so.

### Stopping

- Create an empty `data/stop` to stop at once and release all input.
- Create an empty `data/renew` to finish the lap, save, reload the code and continue.
- Kill the process only if neither works. Buttons may stay pressed.

Exit codes: `0` finished, `1` stopped on a problem (reason on the last console line, screenshot in `data/menu/`), `2` stopped by the user.

## Recovering from a stop

1. Read the last console line and open the newest screenshot in `data/menu/`.
2. Look up the message in `docs/troubleshooting.en.md`.
3. Confirm the screen with `--look`, then run the same command again. Learned data is kept.
4. If it stops twice for the same reason, do not retry. Show the user the message and the screenshot.

Running out of tries is normal. Run again or raise `--tries`.

## Improving results

Work in this order:

1. Fly more laps. Every lap updates the course profile.
2. Check the stream: latency, dropped frames, wired connection, CPU load.
3. Use the dashboard to see where time is lost and where collisions happen.
4. If a course always fails badly at the same place, move its files (`data/profiles/<course>.*`) to a backup folder. The program relearns from the built-in map. Do not delete them.
5. Change the code only after that.

## Code map

| Path | Purpose |
|---|---|
| `run.py` | Entry point and command line |
| `topfun/race.py` | Race loop |
| `topfun/vision.py`, `hud.py`, `compass.py` | Rings, timer and compass from the image |
| `topfun/ear.py`, `shake.py` | Ring passes and collisions from audio and rumble |
| `topfun/plan.py`, `nav.py`, `dyn.py` | Planning, control, drone dynamics |
| `topfun/tunnel.py`, `wall.py` | Collision-prone areas |
| `topfun/learn.py`, `ilc.py`, `arms.py`, `probe.py` | Updates after each lap |
| `topfun/menu.py`, `travel.py`, `route.py` | Menus, rides, walking |
| `topfun/courses.py`, `maps/` | Sites, par times, built-in maps |
| `topfun/lang.py`, `viz/static/i18n.js` | English text for the console and the dashboard |
| `viz/` | Dashboard server and page |

## Changing code

- Back up `data/profiles/` first.
- Make one change at a time, as a general rule. Do not hard-code a fix for a single race or leg.
- Internal strings are Chinese. Add an English entry to `lang.py` or `i18n.js` for any new user-facing text; `tests/test_lang.py` checks the console strings.
- Run `python run_tests.py`.
- Lap times on the same course vary by several seconds. Compare old and new versions over several alternating laps on several courses, and revert if there is no clear improvement.
- Update the Chinese and English documents together.
