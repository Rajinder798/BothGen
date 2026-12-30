# Frame generation

Shows an extra frame between every two of the game, so that motion looks smoother. It works the
same for the PS4 and the PS5 engine, because neither engine knows about it.

## Use

In the app: **Settings**, **Frame generation**. It is kept per game. From a terminal:
`play-game.bat "C:\Games\CUSA00000" --own --frame-generation`.

- Twice the game's frame rate has to fit the display. 60 FPS needs 120 Hz or more. If it does not
  fit, the frames of the game are shown as they come and the report says so.
- The game itself does not run faster. The engine's own counter keeps showing the game's rate.
  A sign in the upper left corner of the game counts all frames shown. The app shows both under the
  last session and in **All sessions**.
- It adds a delay of about half a frame of the game plus the time to make a frame, about 10 ms at
  60 FPS. Without it, 120 FPS from the game itself is better where the PC can hold it.
- Around fast things, and at the screen's edges, a made frame can be wrong for a moment. No frame
  is made across a cut to another scene, or when the game stops: for
  more than 70 ms at 40 FPS and above, and up to 130 ms in a slower game.

## How it works

`framegen/` is a Vulkan layer: a library that the Vulkan loader puts between a program and the
graphics driver when the environment variables `VK_LAYER_PATH` and `VK_INSTANCE_LAYERS` name it.
`tools/play_game.py` sets them for the engine it starts and for nothing else.

- `layer.cpp` gives the engine images of its own instead of the display's. A thread of the layer
  takes each finished frame, makes the one between it and the last, shows that and shows the real
  one half a frame later. Frames are made on a queue of their own and shown on another, if the
  graphics card has them, so the next one is made while the last still waits for its time.
- `generator.cpp` and `shaders/` make the frame. The motion is found between small versions of both
  frames first and refined up to half size, in blocks of 8 pixels, seen from the middle of the two
  frames. Every pixel then blends the motions around it, and standing still, by how well each fits
  both frames. That keeps signs and health bars in place. Nothing is learned from other games or
  downloaded; it is this project's own code.
- `pace.h` decides whether an extra frame is worth making and when the real one is due.

Windows ignores such layers for a program that runs as administrator.

## Build it

`tools/build_framegen.py --compiler "python -m ziglang c++ -target x86_64-windows-gnu"` writes
`build/framegen`. `clang++` on Windows should work too but has not been tried. The installer packs
those files and refuses ones that are older than their source.

## First run on the owner's PC, 29 December 2026

God of War III Remastered in a 1280x720 window, RTX 3050 laptop, 144 Hz display, 474 seconds: 59.9
FPS from the game, 116.0 shown, no freeze, no crash. A frame took 4.0 ms to make while the graphics card
was 54% busy. The layer worked on a queue of its own.

- The owner thought it was not working, because the only counter on the screen said 60. The sign in
  the corner was added for that.
- 1100 of 27832 pairs of frames were taken for a cut to another scene, up to 257 of 600 in ten
  seconds with many effects. No frame was made there. Now a cut has to stand out from the frames
  before it, and the frame after one keeps its place in time. In the next session, 677 seconds, 347
  of 39609 pairs were taken for a cut. 117.7 FPS were shown on average, 111.7 in the slowest ten
  seconds after the start. The owner found it smoother than without frame generation and saw no blur
  or double edges, also in big fights. That session had 3 freezes, the longest 500 ms, of unknown
  cause.
- 120 frames a second do not divide evenly over 144 Hz: some frames stay on the screen twice as long
  as others. At a display setting of 120 Hz each stays equally long. Whether this can be seen is
  not known.

## First run with the PS5 engine, 30 December 2026

Astro Bot in a window, 971 seconds, closed normally: 29.9 FPS from the game on average, twice that shown, 29,065 frames
made. In the first level 16 to 25 FPS became 32 to 50. A frame took 6 to 12 ms to make while the graphics card was
95% busy. The game itself may be slower for it; that is the next thing to measure. For this a file named by
`PS4_RUNTIME_FRAMEGEN_SWITCH` can stop the extra frames while a game runs: it holds 0 or 1.

## It held the game back, found on 30 December 2026

Until then the thread did one thing after the other: make a frame, show it, wait half a frame, show the real one. The game
had to wait for that thread, so it could not be faster than half of what these took: about 31 to 36 FPS in Astro
Bot, where a frame took 12 to 15 ms to make. The snow level ran at 26 to 32. Now making and showing overlap.

Measured with the real layer on a software driver, with the time of the graphics card and its second queue simulated:
a game that needs 28 ms a frame ran at 31.6 FPS before and at 35.6 now, which is all it can do; one that needs 22 ms at
40.9 and 45.2. The time between two shown frames varied by 1.3 ms before and 0.3 now, with a game of even speed, and by 3.3 and
4.1 ms with an uneven one. On the owner's PC, in Astro Bot, the title screen then ran at 58 FPS
with 12 to 14 ms for an extra frame, and in the levels it made no clear difference to the game's frame rate whether they were on.

## Checked before that run

On Linux with a software graphics driver, 29 December 2026:

- Quality, with moving pictures made from 1920x1080 screenshots of God of War III, where the true
  middle frame is known: 37 dB for a camera turn (plain blending of the two frames: 22), 31 dB for
  a very fast one (19), 41 dB for a zoom with rotation (25), 35 dB for a figure in front of a moving
  background (25). A still picture stays exactly the same.
- `framegen-layer` runs a small program through the layer: twice the frames are shown, the window
  changes its size, the game pauses, the window becomes too small. The Vulkan validation layer
  reports no error. Its extra check of the order between submissions reports the engine image read
  by the first copy after it was waited for; a trace of every image showed the right order, so this
  is taken as a false report.
- The Windows library was run by a Windows program under Wine, with the official Vulkan loader and
  through the launcher's own code.

Not tested: full screen, and how even the frames look on a real display. The PS5 engine shows its picture with
the same calls and formats, and its changes to sparse memory go through the layer's lock. In a slow game the engine's own lock is held while a frame waits its turn, so uneven frames
may cost speed there.
