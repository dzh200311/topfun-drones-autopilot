# Usage guide

[简体中文](usage.md) | **English**

## Command-line options

```text
python run.py [site] [options]
```

A site can be given by English name, Chinese name or site code. If omitted, the program asks for it at startup.

| Option | Description |
|---|---|
| `--go` | Ride to the site first, then start racing |
| `--all` | Start at this site and continue through the others. Add `--go` if the character is not there yet |
| `--race N` | Fly race N only (1 to 3) |
| `--tries N` | Maximum tries per race, 15 by default |
| `--redo` | Fly races that have already been passed |
| `--par` | Require the par time in race 3 as well. By default finishing it is enough |
| `--countdown` | The race is already counting down; skip race selection |
| `--list` | Show progress for all 42 races |
| `--look` | Recognise the current screen and save a screenshot, without sending any input |
| `--lang zh\|en` | Console language. Defaults to the Windows display language; can also be set with the `TOPFUN_LANG` environment variable |

Progress is stored in `data/progress.json`, and passed races are skipped. Races flown by hand are not recorded there; use `--race` to pick the race in that case.

### Site codes

| Code | English name | Chinese name |
|---|---|---|
| `hamlet` | Hamlet | 哈姆雷特 |
| `watson` | Watson Bay | 沃森湾 |
| `capri` | Capri | 卡普里 |
| `buckskin` | Buckskin Swamp | 鹿皮沼泽 |
| `balsero` | Balsero | 巴尔塞罗 |
| `downtown` | Downtown | 市中心 |
| `dalton` | Dalton Island | 道尔顿岛 |
| `vicebeach` | Vice Beach | 罪恶海滩 |
| `waning` | Waning Sands | 残月沙滩 |
| `ambrosia` | Ambrosia | 安柏西亚 |
| `gellhorn` | Port Gellhorn | 盖尔霍恩港 |
| `draper` | Draper Island | 德雷珀岛 |
| `moreau` | Moreau Sawmill | 墨卢锯木厂 |
| `millport` | Millport | 米尔波特 |

## chiaki-ng settings

- Use 720p. Both H.264 and H.265 work.
- Use the default key bindings. Restore them if they have been changed.
- Other windows may cover the chiaki-ng window, but it must not be minimised.
- Do not resize the window in flight, or the current lap will be misread.
- Disconnect any physical controller from the PC, or disable it in chiaki-ng, so that two controllers do not send input at once.

## Automatic travel

`--go` and `--all` need the game language set to Simplified Chinese. Before using them, have the character stand at the roadside, not in a vehicle or in water. The program calls a ride with the in-game phone, skips the drive, walks to the van and opens the race list.

| Item | In-game cost |
|---|---|
| Ride | About $60 to $200 each |
| First entry | $250 per location |
| Ferry | $50 each way |

The destination must already be on the map. Locations that are not unlocked yet are skipped and have to be visited once by hand.

> [!NOTE]
> The automatic routes to Dalton Island (ferry) and Ambrosia (bridge) have not been verified on a real PS5. Watch the first run and press F8 if the character goes off course.

### Dalton Island

Travelling by hand is recommended:

1. Board the ferry at the Waxman Island dock and hold ✕ on deck to depart.
2. Walk to the van and open the race list.
3. Run `python run.py dalton`.
4. Take the ferry back by hand when finished.

Rides cannot be called on the island. Do not use `--all` there.

## Stopping and restarting

| Action | Effect |
|---|---|
| Press F8 | Stops at once and releases all input, whichever window has focus |
| Press Ctrl+C in the console | Same |
| Create an empty file `data/stop` | Same, for scripts and remote use |
| Create an empty file `data/renew` | Finishes the current lap, saves, reloads the program and continues |

Do not close the console window directly; buttons may be left pressed.

## Data files

| Path | Contents |
|---|---|
| `data/profiles/` | Course profiles, updated after every lap |
| `data/progress.json` | Passed races and best times |
| `data/logs/` | Flight log of each lap, used by the dashboard |
| `data/menu/` | Screenshots saved when the program stops |
| `data/live.json` | Current flight state, updated continuously in flight |
