# PS5 games: a separate engine behind the same launcher

Added at the owner's explicit request on 28 December 2026, ahead of the PS5 decision
rule in the [execution plan](plan.md). PS4 remains the project's own engine work. One PS5 game, Astro Bot, has
been played for up to 41 minutes at a time, at about 30 FPS on average; see [the runs](#checked-so-far).

`tools/play_game.py` reads the game's own metadata:

| Metadata in `sce_sys` | Console | Engine |
| --- | --- | --- |
| `param.sfo` | PS4 | this project's shadPS4 builds |
| `param.json` | PS5 | [KytyPS5](https://github.com/KytyPS5/KytyPS5) in [Jetsku's fork](https://github.com/Jetsku/KytyPS5), started as a separate program |

The two engines share no code, memory, saves or settings, which keeps the boundary in
`docs/product-vision.md`. `research/ps5` holds this
project's own small patches to KytyPS5, under its licence; no other code from it is kept here.

## Use

```powershell
.\build-ps5-engine.bat                   # once; continues if interrupted
.\play-game.bat "C:\path\to\PPSA00000"   # or drop the folder on play-game.bat
```

The build needs an internet connection and the Visual Studio Build Tools that the PS4
engine already uses. It does not need Qt. It downloads LLVM 22.1.3 (862 MB, of which 217 MB stay in
`build/tools`) and makes a link `C:\kyty-src19` to the engine's source, because the fork's profile only fits
functions compiled from that path. Each title has `build/play/<TITLE_ID>/` with
its saves, shader cache, `ps5-log.txt` with the engine's errors, `ps5-frames.csv` with each frame's time,
`ps5-video-memory.txt` and `last-run.json`.

[Frame generation](frame-generation.md) works here too.

## Upscaling and sharpening

In the app: **Settings**, **Upscaling**. It is there for a game whose file in `config/ps5-patches` has `picture_sizes`, so far
Astro Bot 01.019.000. From a terminal: `--upscaling off|quality|balanced|performance` and `--no-sharpening`.

| Choice | Astro Bot makes its picture at | Pixels |
| --- | --- | --- |
| Off | 1920x1080, its own lowest size | 100% |
| Quality | 1280x720 | 44% |
| Balanced | 1024x576; used on cards below 7 GB until you choose | 28% |
| Performance | 768x432; not played yet | 16% |

The enlarging is done by the game itself, which uses earlier frames for it. This is not DLSS or FSR. With Off, the changes for simpler
models, small shadows and small effects are left out as well; the game's right speed stays. On cards of 7 GB or more nothing is changed
until you choose Quality, Balanced or Performance. No such card has been tested.

**Sharpening** is done when the finished picture is drawn in the window (`research/ps5/sharpen-picture.patch`, `KYTY_PRESENT_SHARPEN`,
0 to 100, can change while the game runs). It moves each pixel away from its four neighbours, less at strong edges, and not far beyond
the darkest and brightest of them. With it four places of the 4K picture are read for each pixel of the window, where one was read before.
The app uses 50: in two pictures of the game that were made smaller to 1024x576 and 768x432 and enlarged again, that came closer to the
original than no sharpening in all four cases, by 0.1 to 0.7 dB. That is a small gain, and those pictures were not enlarged the way the
game does it. Quality with sharpening has been played in four sessions; its cost is in the record of the fifteenth run below.

## Settings

The engine is set through `KYTY_` variables. The build puts the fork's own files next to
`kyty_emulator.exe`, and each start applies, later ones winning:

1. `u59-preset.json`, for every game
2. two switches that take the console's memory as it is used, for PCs with 16 GB
3. on a card with less than 7 GB: big textures without their two largest sizes, and smaller spare memory
4. `u59-preset.<TITLE_ID>.json`, for this game
5. `build/play/<TITLE_ID>/ps5-settings.json`, your own, in the same format

`KYTY_` variables already set in Windows are ignored. `last-run.json` lists what was used.

## Sources and licence

`config/ps5-engine.json` pins `u59-windows-20261118-int22` of Jetsku's fork of KytyPS5. It is
GPL-2.0, based on KytyPS5 and on Kyty by InoriRus (MIT). The fork has settings for Astro Bot,
NVIDIA cards and small processors; the KytyPS5 version pinned before it is reported to stop
before that game's title screen. The fork needs a processor with AVX2. The build also makes a glslang with the SPIR-V
optimizer, because the copy in the PS4 engine build has none. Nothing here is approved
for redistribution; a release would need the same licence and source review as the PS4
engine.

KytyPS5 is GPL-2.0 without "or later", which does not combine with parts that are only under Apache-2.0 in a finished
program that is given to others. Building it on your own PC is not affected. Three such parts were found:

- **SPIRV-Tools**: replaced. `research/ps5/own-shader-check.patch` has its own reader and check for shaders, written from the SPIR-V
  specification and Khronos' grammar file (MIT terms). Only the fork's tests still use the library. On 246 shaders from those tests both read every
  operand alike and both accept all of them; of 12,388 copies with one thing broken, which SPIRV-Tools refuses, the new check notices 95%. It does not look at
  capabilities, decorations or structured control flow. If a rewritten shader fails the check, the engine uses the original one, as before.
- **OpenXR's loader**, for VR headsets: left out with `KYTY_OPENXR=OFF`.
- **The C headers of Vulkan**, also in SDL's copy: open. They hold names, numbers and structures. Khronos gives the registry they are made from
  under MIT as well, so headers made from it are one way out; permission from KytyPS5's authors is another.

This is a reading of the licence texts, not legal advice. FFmpeg (LGPL) still needs its sources and build settings listed.

## Test games

Use a game you own, dumped from your own console, and note where each test copy came
from. A copy of someone else's game does not carry their licence with it. Encrypted
programs are refused, and nothing here decrypts them. No games, firmware or keys belong
in this repository.

## Checked so far

The launcher's detection, its settings and the build recipe have host tests.

First run, 29 December 2026: the owner's Astro Bot dump (01.019.000) on an RTX 3050 laptop card with 4 GB
showed its logos and title screen at 60 FPS and played part of the opening cutscene at 25 to 28 FPS, with
sound. After 345 seconds the engine stopped: `allocate sparse image memory failed: ErrorOutOfDeviceMemory`.
The engine puts ordinary images in system memory when video memory is full, but had no such step for
streamed textures. `research/ps5/full-video-memory.patch` adds it, and the settings for small cards above
lower the need.

Second run, the same evening, with both: 1105 seconds, closed normally. The opening ran at about 30 FPS and
the first level, Sky Garden, at 10 to 20 FPS, both at 2432x1368 inside the game. The graphics card was 98%
busy and held at 87 degrees and 1237 MHz. It used 3.5 GB; textures were only 0.27 GB of that, and about
0.7 GB were pictures the game had not used for thousands of frames, which the settings now release.

Third run, with ray tracing off through `ps5-settings.json`: 1376 seconds, closed normally, 10 freezes instead
of 25 and the longest 3.7 seconds instead of 17.6. Sky Garden ran at about 15 FPS. A frame took the graphics
card 45 to 65 ms at 1237 MHz, spread over the scene, its lighting and shadows, with 5 to 25 ms of waiting. The
game had already gone down to its lowest picture size, 1920x1080.

`config/ps5-patches/PPSA21567-01.019.000.json` therefore lowers that lowest step on small cards, first to 1280x720. It
changes the size tables in memory through the engine's `--game-patch`; the game's files stay as they are. It
also doubles five command buffers, which the engine does by itself only for version 01.018.000. The game's
program holds the expected bytes at every place; a fourth run
of 386 seconds did not use the patch, because an app window from before the update was still running. The app
now notices that.

Fifth run, about 5 minutes, with the patch: the picture was made at 1280x720 and the opening ran at 50 to 57 FPS
instead of 25 to 45. Sky Garden stayed at 11 to 15 FPS. In the one frame measured there the graphics card worked
40 ms and waited 74 ms, so the processor side now holds the game back. The engine reports 700 to 900 write faults a
frame, 50 to 80 microseconds each, 40 to 50 ms a frame over all threads. The fork's Astro Bot settings fix its
write window at 64 KiB, which suits a fast PC; its notes say larger windows help PCs where such faults are slow.

Sixth run, standing still in Sky Garden for 8 minutes while eight engine settings took turns, about four turns
each: none gave more than about 5%; the best was a write window of 1 MiB. The thread that turns the game's
drawing commands into Vulkan work was busy 100% of the time with about 4,600 draws a frame. So the engine is
now built as the fork builds its releases, for speed: with LLVM 22.1.3, link-time optimisation and the fork's
recorded profile of Astro Bot. This build was made on the test laptop on 29 December 2026 without an error.

Seventh run, 453 seconds with that build, closed normally: Sky Garden at 13 to 15 FPS, so the gain is small. The
opening ran at 31 to 55 FPS, less than in the fifth run; the build had ended half a minute before, and the
processor's speed was not recorded. The engine's own counters show where the time goes. One thread reads the game's
commands, six helpers prepare the draws, one thread commits them in order and one gives them to Vulkan. The prepared
draws were ready 99.7% of the time, and the reading and the last thread each spent about half of it waiting. The
committing thread is the limit, as the fork's notes also say.

Eighth run, 685 seconds, closed normally, to measure that thread. Sky Garden ran at 15 to 17 FPS after the laptop had
cooled down. The processor ran at 2.8 to 3.0 GHz there, of 4.5 GHz at most. In 95,000 samples the thread spent 22.5%
of its time in the collector that releases unused buffers, almost all of it waiting for the graphics card: above its
memory mark, which a 4 GB card never leaves in this level, it runs about eight times a frame and first waited for
every unfinished copy to guest memory. A committed draw itself takes 6.5 to 7.5 microseconds; the fork's notes give 5.4 on
a Ryzen 9 7950X3D. `research/ps5/collector-without-waiting.patch` passes over the buffers of unfinished copies
instead; `KYTY_GC_NO_WAIT=0` brings the waiting back.

In the same run seven groups of settings that the fork leaves off were compared, two or three turns each. None gave
a clear gain; all together cost 9%.

With less waiting the graphics card comes next. In a recorded frame of this level at 1280x720 it worked for 40 ms:
12.5 ms for the 2,000 draws of the scene's surfaces, 12 ms of compute work and 4.5 ms for shadows, which are 1,840 of the
4,730 draws and 7.4 of the 17 million triangles. The game's program has settings of its own for this, found by their
names in its scene settings (`ShadowRatioCullingPixelCount`, `DirShadowCascadeCap`, and the choice of a model's detail by
its size on the screen). Four more changes in the game's patch file use them, in memory only like the others: no
shadows narrower than 16 pixels of the shadow map, at most two shadow layers instead of three, and models as detailed
as the lower picture size can show. The fourth lets very small effects fade out sooner.
`research/ps5/switch-game-changes.patch` lets `KYTY_GAME_MODS_OFF` switch such changes while the game runs: a number with
a bit for each change that is off, 1 for the first. The first two cannot be switched while the game runs.

Ninth run, 30 December 2026, 971 seconds, closed normally, with both patches and with frame generation, which had not
run with this engine before. The owner played Sky Garden to its end. The game ran at 19 FPS on average in the first
five minutes of the level (17 to 19 at its start, 15 to 17 in the eighth run without frame generation), and at 23.5 in
the next five with the four changes on, partly because later areas are easier. Frame generation showed twice that. The
slowest 1% of frames were at about 15 FPS. Turns of ten seconds, each against its neighbours:

- With the old waiting 6% and 10% slower. The committing thread's wait for the graphics card fell from about 10 to
  less than 1 ms a frame, and the collector from about 5 to 0.2 ms.
- All four game changes together 8.2% and 8.5% faster. Alone each turn differed too much to tell them apart, as the
  owner was moving. `"start": "off"` in the file leaves one switched off.

The limit has moved: later in the level the committing thread waited 10 to 16 ms a frame for new work while the
graphics card was 95 to 98% busy. That card held at 87 degrees and slowed down from 1,890 MHz to about 1,300. Not
known yet: how much of the card's time frame generation takes from the game. `EXTRA_FRAMES` in the speed test below
switches it off and on for that.

The owner also found the game in slow motion although 30 to 50 FPS were shown. The program explains it: each picture
moves the game on by exactly 1/60 of a second (0x3550 returns it), once, with no catching up. At 20 FPS the game
therefore runs at a third of its speed, whatever is shown. The step has one place, set by the game's own function for
60, 90 and 120 FPS. Two more changes in the patch file use it: `research/ps5/astro-bot-clock.s`, placed in unused
space behind the program, sets the step to what the last pictures took, between 1/60 and, now, 1/24 of a second. Run by
itself with uneven frame times the game's speed came out at 100% for 60 to 30 FPS (100 to 50% before), 95% at
24 (40) and 84% at 20 (34). `KYTY_GAME_MODS_OFF=128` starts without it.

Tenth run, 30 December 2026, 1476 seconds, closed normally, with that step limited to 1/30: the owner played another
level with snow (`bumper_enemy_snowy_canyon`) for 18 minutes and found it smoother, "not very smooth but improved". He named no
problem with movement. The game ran at 26.2 FPS on average there, about 85% of its real speed by the recorded frame times, where a
fixed step would have given 44%. The graphics card was 95 to 98% busy at 87 degrees and about 1,300 MHz. Turns of ten seconds
while he played, so with much scatter:

- Without the extra frames 6.9% faster in the middle of six turns, from -15 to +24%. Frame generation costs about that.
- With all shadow layers 6.6% faster in the middle of five turns, from -3 to +24%, after no gain from leaving one out in the run before.
  So leaving it out gains nothing, and all layers are back.

88% of the frames came exactly two or three 60 Hz periods after the last: 63% after 33.3 ms and 25% after 50. The
engine shows a finished frame at the next tick of a 60 Hz clock, as a console does, so a frame of 35 ms takes 50, and the switching between
the two looks uneven. The fork has a switch to show frames when they are ready, `KYTY_PRESENT_READY_FLIPS`, which had no limit: scenes that can run
faster than 60 FPS would have run too fast. `research/ps5/show-frames-when-ready.patch` keeps two frames at least one 60 Hz period apart.
Astro Bot waits only for its own frames and not for the clock, judged from the functions it imports.

Eleventh run, the same day, 523 seconds, closed normally, with that switch on and a longest step of 1/24: the snow level, played to its end,
at 27.1 FPS on average and about 96% of the game's real speed. The logos and title stayed at 60 FPS. In turns of ten seconds:

- Frames shown when ready: the time from one frame to the next changed by 4.0 ms on average, and by more than 10 ms for 3% of
  the frames. Waiting for the 60 Hz clock: 9.5 ms, and 52%. The frame rate differed by about 3%. The switch is now part of the game's patch file, under `settings`.
- Without the extra frames 8.3% faster in the middle of four turns (0 to 18%). `between.comp` looked at up to five motions for
  every pixel; it now takes equal ones once. That is about half the texture reads in moving Astro Bot pictures, and in tests
  against true frames the result stays within 0.1 dB, once 1.1 dB at 44 dB. Its cost in the game is not measured yet.

The graphics card is the limit, at 87 degrees and 1,370 to 1,600 MHz. So the lowest picture size is now 1024x576, 64% of the pixels of
1280x720.

Twelfth run, the same day, 861 seconds, closed normally, with both: the snow level ran at 29.4 FPS on average (27.1 before) and 98% of
its real speed, and Sky Garden, played to its end afterwards, at 23.9 and 91%. The graphics card had slowed to about 1,280 MHz by then. Without the extra frames the game was
again about 8% faster in the middle of the turns that had no loading in them, although they needed half the texture reads. The reason was not the graphics card's work:
frame generation let the game run no faster than about 31 to 36 FPS. See [frame generation](frame-generation.md).

Thirteenth run, the same day, 1044 seconds, closed normally, with frame generation that no longer waits: three levels in one
run. Sky Garden 24.1 FPS and 91% of its real speed, the snow level 24.8 and 94%, and a cave with mushrooms (`spin_drill_natural_cave`)
28.8 and 97%. Turning the extra frames off made no clear difference any more: 1.1% slower in the middle of ten turns, from -13 to +27%. The title
screen ran at 58 FPS with extra frames that took 12 to 14 ms each, which the old way could not do. The snow level was slower than in the
run before (29.4), where it was played first: now it came after five minutes of Sky Garden, and the graphics card ran at 1,270 MHz and 86 degrees.
Eight stops of more than half a second, all while levels changed or loaded. So heat decides the frame rate now. The game does not ask
for the console's Power Saver mode, so the engine's `KYTY_POWER_SAVER` cannot help it. The owner accepts the softer picture of 1024x576.

Fourteenth run, the same day, 488 seconds, the first with the choice of upscaling: Quality (1280x720) with sharpening. The level
`armadillo_challenge_1` ran at 31 to 50 FPS. **The game crashed** 14 seconds after a new level (`spring_punch_sky_aztec`) had started, which ran at
about 10 FPS while its shaders were built. It was an error in the game's physics: the speed of a small loose object had grown to 10^19 and its
place was no longer a number. The game then reads from a null pointer (0x880472). The numbers from the crash report make the game's own
code stop at the same address outside the engine; with `research/ps5/astro-bot-lost-object.s` it goes on, and objects with ordinary numbers move
as before. Not tested in the game yet. Why the speed grew is not known. Longer steps of the game's clock at a low frame rate may have a part
in it: a console always uses 1/60 of a second.

Fifteenth run, the same day, 2,479 seconds, the longest so far: Quality (1280x720) with sharpening and frame generation, closed normally,
with the change for lost objects in place. The level of the crash was not played, so that change is still not proven in the game. Pauses are left out:

| Part | Seconds | FPS | Speed of the game | Slowest 1% |
| --- | --- | --- | --- | --- |
| `booster_construction` | 1,204 | 26.3 | 93% | 75 ms |
| World map | 93 | 39.3 | 100% | 32 ms |
| `spin_drill_natural_cave` | 412 | 27.2 | 95% | 62 ms |

The cave ran at 28.8 FPS and 97% in the thirteenth run at 1024x576, so 1280x720 cost about 6% there. The two runs did not follow the same path. The
graphics card was at 87 to 88 °C and ran at 1,237 MHz for four fifths of the run.

Sixteenth run, the same day, 316 seconds, the same settings. **The game crashed again** in the level `spring_punch_sky_aztec`, 60 seconds after
it had started. It ran at about 20 FPS; in the last 12 seconds the frames took 50, 150, 400 and at last 1,500 ms. The crash was in another part of
the physics (0xB5F8C3, a thread of the physics engine). So the lost object of the fourteenth run was a result and not the cause: the whole
physics goes out of control in this level. A console always gives it steps of 1/60 of a second, and `astro-bot-clock.s` gives it up to 1/24.
`research/ps5/astro-bot-physics-step.s` limits the step to 1/60 again, for the physics alone. That should keep it stable, as in the runs before the
clock was changed. The price: below 60 FPS loose objects fall and roll slower than the rest of the game moves.

The seventeenth run (1,235 seconds, 30 December) played that level for 922 seconds, from its start to the world map, without a crash. The two runs
before stopped in it after 14 and 60 seconds. One run is not proof, but the fix holds so far. The speed in the level:

| Part of the level (seconds of the run) | Average FPS | Graphics card busy | What limits it |
|---|---|---|---|
| 199 to 490 | 24.4 | 82 to 98% | processor and graphics card, up to 6,000 draws in a frame |
| 490 to 690 | 15.1 | about 47% | the game's own code; the engine waits for it more than half of the time |
| 690 to 1055 | 33.0 | 92 to 98% | graphics card at about 1,440 MHz |

In the slow part the game's clock reaches its longest step (1/24), so the game runs at about 63% of its speed and loose objects at about 25%.
Whether the shorter physics steps have a part in the slowness there is not known: no earlier run came this far.
Three 3840x2160 images did not fit in video memory in this run and were kept in the computer's memory, which is much slower.

The eighteenth run (2,053 seconds, the same engine) averaged 33.2 FPS with 13 freezes. It played the level again for 352 seconds. The slow part came
200 seconds after its start and lasted about 110 seconds; in the seventeenth run it came after about 285 seconds. So it belongs to a place in the level.

The nineteenth run (794 seconds) was the first with `free-old-pictures.patch`. It closed normally. The slow part of the level was not reached.

| | Before (seventeenth run) | With the patch |
|---|---|---|
| Old images left on the card in the levels | 440 to 750 MB | 215 to 340 MB |
| Images put in the computer's memory because the card was full | 3 | 0 |
| Freezes of 0.2 seconds or more, loading included | 13 in 1,235 seconds | 4 in 794 seconds |
| First 240 seconds of the Aztec level | 23 to 24 FPS at about 1,630 MHz | 23.2 FPS at about 1,250 MHz |

The patch freed 59 images that had lost a part of their bytes (2,209 MB in all) and moved 1,225 MB; none failed. The graphics card was much slower from heat in this
run, so the frame rates cannot be compared directly. What is left are depth images (about 140 MB) and images that still own most of their bytes.
Of the runs before, the eighteenth had fewer freezes than the seventeenth too, so one run does not prove the difference in freezes.

The twentieth and twenty-first runs (298 and 321 seconds) had the patch too and played the start of Sky Garden, with the graphics card at 86 to 88 °C. No
crash, and no image went to the computer's memory. The level starts at about 17 FPS with nearly 5,000 draws in a frame, and reaches 20 to 29 further on.
A video of the last run shows no black or flashing pictures. Another player of the fork reports slow motion there after breaking a box or hitting an enemy, on
an RTX 3080 and a Core i7-12700K. In the video the frame rate follows the view and not such events, so that was not seen on this laptop.

### Video memory: what is left to save

From the engine's memory reports of the thirteenth run (1,044 seconds) and from reading the source of
[alielmorsy's port of Ghost of Yōtei](https://github.com/alielmorsy/yotei-port) (GPL-2.0, commit `17e815fd`).

- In the levels the engine used 2,920 to 3,220 MB; its plan allows 2,947.
- 470 to 800 MB of that were images not used for more than 600 frames, most of them 3840x2160 targets written by the graphics card. `KYTY_VRAM_GC_FIX`
  should move such images out, and they stayed. It takes only images that own all of their bytes, and some of these lie over each other's memory,
  so that is the likely reason; the engine's own counters for it were not logged. It never takes depth images, about 110 MB here.
- The pool that keeps freed images for the next of their kind was empty in every report of the levels, because it keeps nothing while memory is short.
  The engine freed 35,120 images (19.9 GB) in that run, and 158,578 (72.9 GB) in the fifteenth run of 2,479 seconds.
- The author of the port measured on Windows that one operation on video memory takes about 15.7 ms while the card is busy. The port therefore keeps
  blocks of 64 MB, reuses large images, and prepares memory before the game draws (`db8c1fc6`, `7c8099c2`, `2de33fd7`).

In the seventeenth run the old images were still 440 to 750 MB, and three 3840x2160 images went to the computer's memory because the card was full.

`research/ps5/free-old-pictures.patch` (`KYTY_VRAM_GC_PARTIAL`, on for small cards) frees such an image once it is unused for 600 frames. The bytes it
still owns first move to the buffer cache, with the same code the engine uses when a newer image takes an old one's place. At most one image goes
every four frames. Depth images stay. The video memory file now says for each large old image why it is kept, and how many were freed.
Tested on a software graphics card: after an image is freed and used again, every pixel of it and of the newer image is right. It has been
played once, see the nineteenth run.

`research/ps5/reuse-pictures.patch` (`KYTY_NATIVE_IMAGE_POOL_KEEP_MB`) lets the pool keep images of up to 4 MB while memory is short. The video
memory file also lists how many images and memory blocks the driver made and removed since the last report, how many images were reused, and how long
that took. **It did not help**, so it is off (0): in the twenty-second run, 34 turns with and without it differed by 0.2%, and making and removing
images mostly took under 10 ms in ten seconds. The highest was about 110 ms, with 380 ms for memory blocks, while a level loaded.

### The twenty-second run: the whole Aztec level

785 seconds with nine patches, the first with this project's own shader check: no crash, 32.7 frames a second on average, about 26 in
`spring_punch_sky_aztec` from start to end, three freezes, two of them at loading. The part that ran at 15 with the card half idle did not show up; the card was
busy 97 to 99% of nearly the whole level, at 86 to 88 °C and 1,237 MHz (about 1,890 when cool). The player saw graphics that came late and flickered.

Two findings in the video memory file:

- One 293 MB buffer of game data lies in the PC's memory from the loading of the world map on, because video memory was full then. It is used in
  nearly every frame and never moves back. `gpu-transfers.txt` now records what goes between the PC's memory and the card, to see what that costs.
- Above the planning budget the engine frees buffers that nothing bound for 10 to 20 frames. It cannot see reads through pointers, so it can free data
  that is in use; the next read gives zeros until the data is back. `research/ps5/keep-pointer-reads.patch` (`KYTY_GC_KEEP_POINTER_READS`) remembers
  what is read this way and leaves it alone, except when memory is nearly out. The file counts how often data was missing, and how
  often it had just been removed. Its logic is tested; whether this is the flicker is not known yet.

### Finding out what the game's own code does

With a file named `record-code.txt` in the game's folder in `build/play`, `tools/code_samples.py` looks about forty times a second at the place in the
code where each of the five busiest threads is, and writes the most frequent places to `ps5-code-samples.txt`. It keeps addresses only, no code or data
of the game. This is for the part of the Aztec level that runs at 15 FPS while the graphics card is half idle.

To compare such settings, put `ps5-speed-test.json` in the title's folder: `{"seconds": 8, "ways": {"name":
{"KYTY_X": "1"}}}`. While the game runs the ways take turns, each between two turns of the usual settings, and
`last-run.json` lists the median gain of each. `"after": 300` waits that many seconds first, and `"always": {...}`
holds settings for the whole run, such as the engine's own measurements: `KYTY_CP_GAP_STATS` (time of the
committing thread by cause) and `KYTY_CP_SAMPLER` (what it is doing, sampled). `last-run.json` also has the
processor's real speed under `cpu`, and Windows' power mode. `"until": 480` ends the turns after that many seconds, and
`"last"` names the way that then stays. `{"EXTRA_FRAMES": "0"}` in a way stops the frames made by frame generation.

F12 saves a picture to `user/screenshots` in the title's folder and F2 shows the engine's own speed display.
The fork's notes measured about 6.3 GB for this
game on a larger card, so 4 GB stays the main limit.
