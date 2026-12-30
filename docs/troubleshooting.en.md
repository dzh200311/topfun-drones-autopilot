# Troubleshooting

[简体中文](troubleshooting.md) | **English**

When the program meets a screen it cannot recognise, it stops, prints the reason and saves a screenshot to `data/menu/`. Course profiles are saved after every lap, so running the same command again continues from there.

## Startup

| Message | What to do |
|---|---|
| No chiaki window found | Start chiaki-ng, connect to the PS5 and make sure the window is not minimised |
| The current screen is not recognised | Return to the race list and run again. If the game is not in Simplified Chinese, switch the language and try again |
| The par time on screen does not belong to this site | The site in the command does not match where the character is |
| The cursor cannot reach race N | The race is locked. Pass the previous one first |
| Race N started instead | Run again and choose the race with `--race` |

## In flight

| Symptom | What to do |
|---|---|
| The stream has not updated for N seconds | Check the network and the chiaki-ng connection |
| Not passed after N tries | Run again; the program keeps what it has learned. `--tries` can also be raised |
| Times get noticeably worse | Check stream latency and dropped frames, and prefer a wired connection. Close programs that load the CPU |
| One race always goes badly wrong at the same place | Move that course's files out of `data/profiles/` as a backup. The program relearns from the built-in map |

## Travel

| Message | What to do |
|---|---|
| Could not open the ride app on the phone | Move the character to the roadside, away from water and obstructions, and try again |
| The character cannot reach the van | Walk to the van by hand, open the race list and run again without `--go` |
| A location is missing from the activity list | It is not unlocked yet. Visit it once by hand |

The entry fee is paid at most once per run. If the program cannot confirm a payment it stops and does not pay again.
