# PS5 games: a separate engine behind the same launcher

Added at the owner's explicit request on 28 December 2026, ahead of the PS5 decision
rule in the README. PS4 remains the project's own engine work. No PS5 game has been run
through this launcher, so this is not a compatibility claim.

`tools/play_game.py` reads the game's own metadata:

| Metadata in `sce_sys` | Console | Engine |
| --- | --- | --- |
| `param.sfo` | PS4 | this project's shadPS4 builds |
| `param.json` | PS5 | [KytyPS5](https://github.com/KytyPS5/KytyPS5), started as a separate program |

The two engines share no code, memory, saves or settings, which keeps the boundary in
`docs/product-vision.md`. No KytyPS5 code is copied into this repository.

## Use

```powershell
.\build-ps5-engine.bat                   # once; continues if interrupted
.\play-game.bat "C:\path\to\PPSA00000"   # or drop the folder on play-game.bat
```

The build needs an internet connection and the Visual Studio Build Tools that the PS4
engine already uses. It does not need Qt. Each title has `build/play/<TITLE_ID>/` with
its saves, shader cache, `ps5-log.txt` and `last-run.json`.

[Frame generation](frame-generation.md) is meant to work here too, and is not tested with this engine.

## Sources and licence

`config/ps5-engine.json` pins KytyPS5 release `KytyPS5-2026-12-04-d3e3251`. It is
GPL-2.0, based on Kyty by InoriRus (MIT). The build also makes a glslang with the SPIR-V
optimizer, because the copy in the PS4 engine build has none. Nothing here is approved
for redistribution; a release would need the same licence and source review as the PS4
engine.

## Test games

Use a game you own, dumped from your own console, and note where each test copy came
from. A copy of someone else's game does not carry their licence with it. Encrypted
programs are refused, and nothing here decrypts them. No games, firmware or keys belong
in this repository.

## Checked so far

The launcher's detection and the build recipe have host tests. All 39 KytyPS5 shaders
compile with the glslang built here, and its CMake configuration succeeds twice in a row
on Linux. The Windows build and PS5 games are untested.
