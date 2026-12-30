# Playing a real game folder

Added at the owner's explicit request on 27 December 2026, ahead of the G5 gate.
It is a way to test a game, not a compatibility claim; see the first run below.

`tools/ps4_launch.py` runs only reviewed homebrew and always passes
`--startup-audit`. That audit exits at the first import the engine does not
implement, so no commercial game can pass it. `tools/play_game.py` starts the
same engine without the audit. Missing functions become logged stubs. The
homebrew launcher, its checks and the engine are unchanged.

## The app window

Double-click `open-app.bat`. The window lists the games in the `games` folder and
any folder added with **Add a game**. **Play** detects PS4 or PS5 from the game's own
files and starts the right engine without a console window. **Settings** holds full
screen, [frame generation](frame-generation.md), [upscaling](ps5-engine.md#upscaling-and-sharpening) for Astro Bot, frame rate and, to compare engines, the engine; they are kept per game in
`build/play`. After a session the window shows the frame rate and the freezes.
Arrow keys, Enter and Esc or a standard controller move through it; the controller is
ignored while a game runs. Covers and backgrounds are read from the game's own
`sce_sys/icon0.png` and `pic1.png` or `pic0.png`; nothing is downloaded.
**Remove from list** never deletes a game.

`tools/game_app.py` is a front for `play_game.py`, so both start games the same way.
The page is drawn by Microsoft Edge, or Chrome, in app mode with its own profile. It is
served to this computer only, on a random port, and answers only the window that
holds its random key. It still needs Python and this folder, so it does not meet the
Python-free release goal in the README. It has been used on Windows
to start God of War III Remastered and play full sessions.

An [installed version](installer.md) of the same app needs no Python and no project folder.

### When the game does not start for lack of memory

Up to engine layer 16 the engine asked Windows for the console's whole memory when it started: 10.3 GB
for God of War III. On a PC with 16 GB that can fail while other large programs are open. This was
seen on 29 December 2026, three starts in a row that ended after 0.2 seconds, 17 seconds after a
session that ran normally with the same engine. Before two later starts that worked, 10.1 and 10.2 GB
were free, so it was close each time.

Layer 17, `growing-memory.patch`, asks for each part when the game first maps it. The game's own
messages show it using the first 5.4 GB, so about 6 GB are expected. The log says how much was taken.
If Windows refuses memory of this kind, the engine asks for all of it at once as before. A game that
needs more while it runs can now be refused in the middle; before, that was decided at the start.
The new code gave the same results as the old one in 20,000 random operations under Wine. It ran on
Windows on 29 December 2026 for 979 seconds: 5423 MB were taken, with 10.2 GB free before the start.

If there is still too little, the app says how much was free and which programs hold the most. The
logs of the last five runs are kept next to the newest one.

### More in the app window

- **Engines** (top right) builds or updates the PS4 and PS5 engines with the same scripts as
  `build-engine.bat` and `build-ps5-engine.bat`. It shows the step, and it can be stopped and
  started again later. The button says "Engine update ready" when the source is newer than the
  built engine. No game can start while an engine is being built. The full output is in
  `build/play/build-ps4.txt` or `build-ps5.txt`.
- **All sessions** lists earlier sessions with their frame rate and freezes. They are kept in
  `build/play/<game>/history.jsonl`, starting with the last session before this was added.
- **Saves** lists copies of the saves. One is made before every session if something changed, and
  the newest 20 are kept in `build/play/<game>/save-copies`. Restore copies the present saves first.
- **Keyboard** changes keys. When another button would lose its only key, the two swap. The first
  list of keys is kept in `default.original.ini`, and Reset keys puts it back.

These four were tested with automatic tests and in a browser on Linux, with stand-ins for the
build and the game. They have not been used on Windows yet.

## Use from a terminal

Drop a game folder on `play-game.bat`, or run:

```powershell
.\play-game.bat "C:\path\to\CUSA00000"
.\play-game.bat                         # the last game again
.\play-game.bat --check                 # check files without starting
.\play-game.bat --fullscreen
.\play-game.bat --reset-config          # default settings; saves are kept
```

The folder needs `eboot.bin` and `sce_sys/param.sfo` from a decrypted dump of
your own copy. Encrypted programs are refused; nothing here decrypts them. A
sibling `-UPDATE` or `-patch` folder is applied by the engine.

Each title has `build/play/<TITLE_ID>/`, with its saves, shader cache and
`user/config.json`. After each run, `last-run.json` lists the exit code, critical
errors, stubs the game called and missing firmware modules.

To try a newer shadPS4, put its files in `build/play/engine/`. It is used first.
Back up `build/play/<TITLE_ID>/user/home` before switching.

PS5 game folders are detected and use a different engine; see [PS5 engine](ps5-engine.md).

## God of War III Remastered (CUSA01715, CUSA01623)

### First run, 27 December 2026

CUSA01715 v1.02 on the strict engine, RTX 3050 Laptop, driver 621.47, 16 GB RAM.
The owner played for about 20 minutes: opening videos, first area, combat,
climbing and grappling. The log has no critical errors, autosaves were written and
the engine exited with code 0. Loading a save was not tested and gameplay FPS was
not recorded.

Defects seen in screenshots: sky and snow blown out to white in every outdoor
shot, and one shot with a striped, corrupted texture. This is in-game, not
playable, and does not close G5.

### Cause and the engine that fixes it

The game writes the scene's brightness to a small image and reads it back through
another image that shares the same memory. Ordinary shadPS4 does not pass data
between the two, so exposure is wrong. The
[eltutz fork by cuesta4](https://github.com/cuesta4/shadPS4/tree/eltutz) fixes
this and is where SpartanPort's rendering fixes come from.

Put these two files from its
[latest release](https://github.com/cuesta4/shadPS4/releases/latest) in
`build/play/engine/`:

- `shadps4-eltutz.exe`
- `God_of_War_III_Remastered.xml`

The launcher then uses that engine with the fork's documented settings, and turns
on its texture fix, 120 FPS and video-skip patches. Use `--fps 60` for the
original speed. The patches cover CUSA01715 v1.02. When the engine changes, the
launcher first copies the saves to `save-backup-<time>`, and each engine keeps its
own shader cache. Use `--own` to run the project's engine instead.

This is a third-party GPL-2.0-or-later build, not this project's engine, and is not
redistributed here. Results with it must be reported as the fork's results.

### Fork runs, 27 December 2026

Engine: eltutz v3, revision `eb325fbd`, started by this launcher with 120 FPS. Same
game and laptop as the first run. FPS figures are what the owner saw on screen, not
a measurement.

| Run | Length | FPS seen | Graphics pipelines compiled | Exit |
| --- | --- | --- | --- | --- |
| 1 | 28 min | mostly 120, dips to about 30 | 1,462 | hung while closing (`0xCFFFFFFF`) |
| 2 | 10 min | 120 for about 90-95% of the time, lowest about 65 | 53 | normal (0) |

No critical errors in either log. The owner reports the picture looks right in run 2;
three screenshots from run 1 show the blown-out sky fixed. The owner
quit and loaded a manual save, and reports that it loaded correctly. Trophies do not
unlock.

### The project's own engine

`config/image-aliasing.json` lists six layers over the strict engine:

1. `image-aliasing.patch`: images that share guest memory exchange their newest GPU
   contents when one of them is used. The rule for which images may be copied is
   adapted from cuesta4's fork (commit `189ca3b690d9c89453e6622980ee3db170c231a7`,
   GPL-2.0-or-later); tracking and ordering were written for this engine's older
   texture cache.
2. `background-pipelines.patch`: driver pipelines for draws that use a depth buffer are
   created on four worker threads, and those draws are skipped until then. Skipping
   unfinished draws is also what the fork does; this code was written for this engine.
   Full-screen passes, compute and the translation of each new shader still wait.
3. `frame-rate-log.patch`: every 10 seconds the log gets the average frame rate, the
   average of the slowest 1% of frames and the longest frame; every gap of 200 ms or
   more between frames is logged too. Loading screens can count as such a gap.
4. `graphics-thread-cost.patch`: the engine warned about an unsupported predication
   command up to 1,300 times a frame, and formatted each one before dropping it as a
   duplicate. It now warns once. The log also gets the share of time the graphics thread
   was busy or waited for the game, the graphics card or the display, and each kind of
   image copy from layer 1 once.
5. `background-readback.patch`: small images that the game reads on the CPU, such as its
   8x9 brightness image, are written back when the graphics card has finished instead of
   stopping the graphics thread. The game sees them about a frame later. A result is
   dropped if the game freed or rewrote the memory meanwhile. cuesta4's fork also does
   this in the background; this version was written for this engine. The log lists each
   size read back, and image copies that layer 1 refused.
6. `texture-readback-fix.patch`: only 1x1 images are read back in the background. Layer 5
   did it for every size, and the game unpacks its textures the same way.

```powershell
.\build-engine.bat            # needs the VS Build Tools used for the strict engine
.\play-game.bat --own         # play with it
```

The build has its own checkout and output folders, so the strict engine, its evidence
and the fork are unchanged. Running it again continues an interrupted build, or adds a
new layer and rebuilds only what changed. Do not play while it builds.

With `--own` the launcher gives the game 2 GB more memory, turns GPU readbacks off and
applies the texture and video-skip patches from `build/play/engine/`. The texture
corruption comes from the game running out of video memory, not from the engine.

`last-run.json` has `alias_copies` (0 means layer 1 never triggered) and `stalls`:
shader work of 20 ms or more that the game had to wait for. `frame_rate` has the totals
and a 10-second timeline; the launcher prints the main figures when the game closes.

With an NVIDIA card the launcher also runs the driver's `nvidia-smi` every two seconds, for
every engine. `last-run.json` has the totals under `gpu` (load, memory, clock and
temperature of the whole card, other programs included) and `gpu.csv` has the samples.

#### Run with layer 1 only, 27 December 2026

9.4 minutes, exit 0, no critical errors. `alias_copies` reached its limit of 32: the log
shows the brightness image being passed along from 1920x1080 down to 8x9. The owner
reports the bright areas look right, but heavy stutter, freezes and visual glitches.
Two screenshots show striped and black textures. That run had no texture patch or extra
memory, used readbacks, and compiled 561 graphics pipelines while the game waited.

#### Run with layers 1 to 3, 28 December 2026

17.4 minutes from a save, keyboard, exit 0, no critical errors. Average 53.4 FPS with a
60 FPS cap, worst 10 seconds 34.2, median 1% low 29.5, three gaps of 200 ms or more
(longest 474 ms). No shader stall of 20 ms or more; 24 pipelines were built in the
background. One screenshot shows no striped or black textures, but a light on the left is
cut off in a straight line at half the screen height; the cause is not known, and it has
not been compared with the fork.

Slow windows had about 1,130 predication warnings a frame and windows at 60 FPS about
335 (correlation with frame time 0.73). Both follow the number of draws, so this does not
show how much time the warnings cost.

#### Run with layers 1 to 4, 28 December 2026

7.9 minutes from a save, exit 0, no critical errors. Average 54.5 FPS with a 60 FPS cap,
worst 10 seconds 44.0, median 1% low 29.6, two gaps of 200 ms or more (longest 250 ms).
Skipped duplicate messages fell from 38.7 million to 4. The route was not the same as in
the run before, so the FPS figures do not measure layer 4 on their own.

The graphics thread spent 34 to 40% of the time waiting for the graphics card, also in
scenes at a steady 60 FPS. The "busy" share of 60 to 66% includes polling for the game.

The light defect is still there: some light covers only the top-left 960x540 of the
picture, a quarter of the screen. The cause is not known.

#### Run with layers 1 to 5, 28 December 2026: rejected

3.1 minutes, exit 0. Average 58.7 FPS, one gap of 404 ms, and no time spent waiting for the
graphics card. Textures were scrambled in every outdoor screenshot. The log shows why: the
game reads back R32G32B32A32Uint images of up to 16 MB while it loads textures, and layer 5
delivered them after the textures had been read from guest memory.

`nvidia-smi` samples: graphics card 37% busy on average and 47% at most, 1,703 of 4,096 MB,
87 C at the hottest. The graphics thread was 94 to 95% busy in most windows, so the
processor side is the limit in this run.

#### Run with layers 1 to 6, 28 December 2026

Started with the Play button of the app window. 18.3 minutes from the save used before, to a
later checkpoint; exit 0, no critical errors. Both screenshots show clean textures, and the
owner reported no scrambling, so layer 6 undoes the damage of layer 5.

Average 55.6 FPS with a 60 FPS cap, worst 10 seconds 38.4, median 1% low 21.3, four gaps of
200 ms or more (longest 391 ms). In the slower windows the graphics thread spent 34% of the
time waiting for the graphics card, which is the price of reading these images back at once.

The light defect is still there, with edges at exactly x=960 and y=540. The log shows that the
game uses 1920x1080 and 960x540 images at one address (0x2ca910000), but nothing yet connects
them to the defect. The saved pipelines show a scene with 2x multisampling and light added in
passes with one sample.

Layer 7 does not change any picture. F12 now also writes `user/log/frame_N.txt`: every draw,
clear, copy and resolve of one whole frame, with the sizes of the images it used.

#### The light defect: cause and fix, 28 December 2026

The owner recorded a frame at the defect with layer 7 (5 minutes, exit 0) and took a screenshot
of the same place with cuesta4's engine (4 minutes, exit 0), where the floor is lit correctly.

Of the 752 draws in the frame that name a depth buffer, one is cut short: the clear of the
1920x1080 light mask at 0x2c42d0000 to white. The 960x540 depth buffer of the pass before is
still attached. The draw neither tests nor writes it, so the console ignores it. The engine
attached it anyway, and Vulkan limits drawing to the smallest attachment. Only the top-left
960x540 became white; the rest kept old shadow.

8. `unused-depth.patch` leaves out a depth buffer that cannot affect the draw. The rule is
   cuesta4's (`eccbeae3da6109f51b579b16352e137af6b18af2`, "omit no-op depth attachments").
   Applied to the recorded frame it changes two draws, that clear and one already drawn in
   full, and leaves the other 750 alone.
9. `recurring-readback.patch`: in the same run the graphics thread waited for the graphics
   card for about 35% of the time. Each frame writes two sets of 8x8 images and one 64x32
   volume that the engine then reads back at once. An image like these, read back in at least
   nine frames close together, no larger than 512 KiB and not in a format used to unpack
   textures, now arrives in the background. Textures are still waited for (see layer 5).

#### Run with layers 1 to 9, 28 December 2026

3.4 minutes, exit 0, no critical errors. The floor in the cave is lit across the whole picture,
and in the frame recorded there none of the 433 draws to a picture is cut short. The textures in
the one screenshot are clean; other places have not been checked since layer 9.

The wait for the graphics card fell from about 35% to 0 to 2% in most windows, and to 15% at
most. Average 58.1 FPS with a 60 FPS cap, worst 10 seconds 51.2, one gap of 346 ms. Half of the
10-second windows are at 59.8 or 59.9. The slow ones have up to 22 frames of 50 to 117 ms, together
with the remaining waits. That fits textures being read back while the game loads them, which
layer 6 waits for on purpose, but it has not been traced.

#### Layer 10: textures are no longer waited for

10. `shared-readback.patch`: while an area loads, the game unpacks textures into linear images
    of up to 16 MB, and the engine stopped until each had reached guest memory, because the
    texture is loaded from there. Such an image now goes to guest memory in the background. Until
    it arrives, anything on the graphics card that needs the range copies from the same staging
    buffer, so it cannot read guest memory too early, which was the fault of layer 5. The pages
    are watched meanwhile, and a page the game writes to first is left to the game. Deciding
    this per page is cuesta4's idea; the code is new. Above 256 MB on the way, the engine waits.

A program of the game that reads such an image with the processor right after the graphics card
reports it finished can still see old contents for a frame or two. Every 10 seconds with
background readbacks the log says how many there were, how often they were used before they
arrived, and how often the engine still had to wait.

Its page bookkeeping is tested against a model.

#### Run with layers 1 to 10, 28 December 2026

28.9 minutes, exit 0, no critical errors, no screenshot. The owner reports that the textures
looked right the whole time. Average 58.0 FPS with a 60 FPS cap,
worst 10 seconds 48.7, median 1% low 27.5; 94 of 172 windows above 59. Ten gaps of 200 ms or
more: the two longest, 940 and 884 ms, are while quitting and while the save loads.

About 3 GB were read back in the background, results were used on the graphics card before they
arrived hundreds of times, and nothing waited for them. The loading windows are no longer the
slow ones. In most of the windows under 57 FPS nothing is loading, and the graphics thread waits
for the graphics card in up to 30 frames of 50 to 100 ms, while the card itself is only 30 to 70%
busy. The likely cause, by reading the code and not measured: the texture cache evicts images
from about 1.3 GB on a 4 GB card, and waited for the card twice each time it evicted a rendered
image.

11. `background-eviction.patch`: evicted images leave in the background like the textures of
    layer 10. An unpacked texture that guest memory already has is not sent a second time. When
    a buffer may have replaced the image, that is checked in a later frame. It still waits if a
    buffer shares a page with the image. Layer 10 could also leave the rest of a page outdated in
    the buffer cache; pages are now completed as a whole. The log names the place in the engine
    for every wait of 20 ms or more, up to 500 of them.

#### Run with layers 1 to 11, 28 December 2026

18.5 minutes, exit 0, no critical errors, no screenshot. No wait for the graphics card of 20 ms
or more in the whole run, and 0% of the graphics thread's time in every window. One gap of
200 ms or more (200 ms, against ten in the run before). Average 57.7 FPS, worst 10 seconds 49.2.

The first 330 seconds average 59.6 FPS with the graphics thread 66% busy. The rest averages 56.9
with the thread 86% busy, up to 100%, and the card about half busy: the processor side is the
limit there. The image cache read back 17 GB in the run while the card held about 1.4 of its
4 GB. In the slower part it was 200 MB in every 10 seconds.

12. `memory-limits.patch`: images leave from 50, 65 and 82% of the video memory budget. The old
    limits began at about 1.2 GB on this card and removed images after 16 unused frames when
    memory was plentiful, but after 80 or 160 when it was short. It is now 600, 120 and 30.
    The patch also adds a sampling profiler for the graphics thread, on Windows only and only
    when `PS4_RUNTIME_PROFILE` is set, which the launcher does for this engine. It writes
    `user/log/graphics_thread_profile.txt`. Offsets are resolved with
    `ps4-runtime-research.map` of the same build.

It compiles on Linux. The profiler was compiled for Windows and run on a small program under
Wine.

#### Run with layers 1 to 12, 29 December 2026

35.5 minutes, started from the [installed app](installer.md), exit 0, no critical errors, no
screenshot. Average 59.4 FPS, worst 10 seconds 49.8; 171 of 206 windows at 59 or more, against 46
of 108 in the run before. No wait for the graphics card of 20 ms or more. 4.5 GB were read back,
against 17.6 GB in a run half as long. Four gaps of 200 ms or more: 863, 417, 300 and 232 ms.

The profile has 622,721 samples. In 45% of them the thread only asked again whether the game had
written a label. In the slow windows it worked almost all the time, spread thinly: the driver 18%,
copying memory 17%, finding images 7%, giving texture memory back 3%, working out texture layouts
2%, and choosing the shader version, whose parts add up to roughly 10%. The gaps come while an area
loads or new shaders are translated.

13. `repeated-work.patch`: the same results with less work. The image search and the texture layout
    remember exact answers; the first idea is from cuesta4's fork. A shader version that still fits
    is found without building a full description first. Texture memory is given back on another
    thread. Waiting for the game pauses for about a microsecond between questions. The log now says
    how much texture data comes from the game and how much of it again and again. The launcher also
    stops this engine from writing messages to a console that nobody sees.

The files it changes compile on Linux. The new shader check gave the same answer as the old one in
390,000 random cases. The new helper parts were also run as a Windows program under Wine.

#### Run with layers 1 to 13, 29 December 2026

The engine was updated on Windows with the app's **Engines** button. 15 minutes, exit 0, no
critical errors, no wait of 20 ms or more, no screenshot; the owner reports that the graphics look
right. Average 59.6 FPS, worst 10 seconds 53.4, median 1% low 57.6; 78 of 87 windows at 59 or
more. Three gaps of 200 ms or more (334, 317 and 235 ms), all while an area loads. In the 334 ms
gap the thread was waiting for the game about half of the time.

The graphics thread's busy share in this run is too high: the new pause was counted as work.

Textures that the engine had not seen before, or had removed, came to up to 9.4 GB in 10 seconds,
several times what the card holds, while 1.4 to 2.3 of its 4 GB were in use.

14. `texture-residency.patch`: images leave from 82, 90 and 96% of the budget instead of 50, 65 and
    82%. Two textures written by the game that overlap in memory no longer remove each other after
    32 submissions, less than a frame, but after 300 frames. When an image rendered or unpacked by
    the GPU is sent to guest memory, older textures over the same memory are marked to load again;
    before, only their early removal hid that. The log tells textures that are new from those that
    left for space and those that another image replaced. The pause counts as waiting.

#### Run with layers 1 to 14, 29 December 2026

31.8 minutes, exit 0, no critical errors, no screenshot; the owner reports that the graphics look
right. Average 59.6 FPS, worst 10 seconds 50.6, median 1% low 57.8; 170 of 190 windows at 59 or
more. Three gaps of 200 ms or more: 700, 617 and 250 ms. Two waits for the graphics card of 20 ms
or more, 79 ms at most. Up to 2.5 GB of the card in use.

At most 5 MB of textures in 10 seconds came back after leaving for space, so that is solved. About
42 GB in the whole run came back after another image replaced them, and 56 GB count as new. That
is more than the game holds, so some textures still seem to be made again in other sizes.

With the pause counted as waiting, the graphics thread is busy 49% of the time in the median. The
slow windows are at 75 to 100%. There the engine copies up to 8 million small buffers in 10
seconds, about 13,000 for each frame, and the driver takes 23% of the work.

#### First run at 120 FPS, layers 1 to 14, 29 December 2026

16.3 minutes with the 120 FPS patch, started from the project folder, exit 0, no critical errors,
no wait for the graphics card of 20 ms or more, no gap of 200 ms or more, no screenshot. Average
105.3 FPS, worst 10 seconds 52.3, median 1% low 58.2, longest frame 100 ms. Of 96 windows, 47 are
at 115 or more, 29 at 90 to 115, 18 at 60 to 90 and 2 below 60. The slow ones have the graphics
thread at 94 to 100%. The card is 69% busy on average. The owner reports normal speed and correct
graphics.

15. `copy-reuse.patch`: a small range of the game's memory that was copied for a draw is not copied
    again until the game synchronizes: a new submission, a wait or signal, a cache flush, or a
    write by the GPU. Memory the constant engine wrote to in between is always copied. One reuse in
    16, later one in 1024, is compared with the game's memory; after three differences reuse stops
    for the session, and the log says so. cuesta4's fork also reuses copies, but compares each
    one. These copies are no longer checked for conflicts between draws, which they cannot have.

The rule was also tested on a model of memory.

#### Second run at 120 FPS, layers 1 to 15, 29 December 2026

11.7 minutes, exit 0, no critical errors, no wait of 20 ms or more, no gap of 200 ms or more.
Average 113.2 FPS, worst 10 seconds 66.7, median 1% low 59.1, longest frame 113 ms. Of 61
windows, 38 are at 115 or more, 20 at 90 to 115, 3 at 60 to 90 and none below 60. The scenes were
not the same as in the run before. The card is 63% busy on average.

96 million small ranges (457 GB) were reused and 223 million (470 GB) copied. No comparison found a
copy that was out of date. The one screenshot shows no fault. In the slow windows 8% of the
graphics thread's work was the comparison itself: it read the copy back from memory on the card.

16. `reuse-sample.patch`: one copy in 64 is also kept in ordinary memory, and each reuse of that one
    is compared with it instead.

The files it changes compile on Linux. The engine with this layer has not been built on Windows
or played.

#### Third run at 60 FPS with frame generation, layers 1 to 17, 29 December 2026

979 seconds, through the end of the Poseidon fight to the first area after it. No crash. 58.8 FPS on
average, 42.2 in the slowest ten seconds, 5 freezes. Shown with frame generation: 106 FPS on average
with loading included, mostly 118 to 120 in play.

| Time | Length | What the log shows then |
| --- | --- | --- |
| 513 and 514 s | 463 and 216 ms | an area with Poseidon being loaded |
| 661 s | 1576 ms | a scripted part of the fight, 254 MB of new textures |
| 682 s | 2064 ms | an automatic save just before; other automatic saves caused no freeze |
| 761 s | 917 ms | the next area being loaded |

In the two longest the graphics thread had nothing to do: it waited for the game. Whether the game
stops there on a console too is not known. No memory was asked for at those times. In the slow parts
of the fight (551 to 581 s and 692 to 712 s) the graphics thread was 87 to 100% busy, so the processor
was the limit. The graphics card was at 87 C.
