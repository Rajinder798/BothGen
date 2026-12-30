# BothGen

**Play your own PS4 and PS5 games on a normal Windows laptop, from one window.**

You choose a game folder that you dumped from your own console and press Play. BothGen sees whether it is a
PS4 or a PS5 game, starts the right engine, picks settings that fit your graphics card, and keeps the saves
of each game apart.

> **Early testing. There is no download yet.** Two games have been tested, on one laptop. You can build it
> from source for yourself. Engines and setup files may not be shared until the
> [licence audit](docs/release-audit.md) is finished.

BothGen is not made or approved by Sony. It contains no games, firmware or keys, and nothing here decrypts
games.

## What works today

Measured on the owner's laptop: Intel i5-11400H, RTX 3050 Laptop with 4 GB, 16 GB of memory, Windows 11.

| Game | Console | Result | Record |
| --- | --- | --- | --- |
| God of War III Remastered (CUSA01715) | PS4 | About 60 FPS in long sessions, or about 117 shown with frame generation. Saves load. Short stutters while an area loads. | [PS4 runs](docs/play-game.md) |
| Astro Bot (PPSA21567, 01.019.000) | PS5 | **Not smooth enough to call playable.** Logos and title at 60 FPS, the opening at about 50, three levels at 24 to 29 on average, two of them played to their ends; about twice that shown with frame generation. | [PS5 runs](docs/ps5-engine.md) |

No other commercial game has been tested, so please do not read this as a compatibility list. The next goal
is Astro Bot at a steady 30 FPS.

## What the app does

- **One window for both consoles**, for mouse, keyboard or controller. Covers come from the game's own files.
- **Settings that fit small graphics cards.** The PS5 engine first stopped in Astro Bot's opening because 4 GB
  of video memory was full. With this project's patch and settings it has since run for more than 20 minutes.
- **Frame generation**, this project's own code. It shows a made frame between every two of the game. It is tested
  with both games. [How it works](docs/frame-generation.md)
- **Copies of your saves** before a session, a list of sessions with frame rate and freezes, and keys you can change.
- **Engine updates** from the app when it runs from the project folder.

## Try it

This is for people who are used to building software. You need Windows 10 or 11, a graphics card with
Vulkan, Python 3, Git and the Visual Studio 2022 Build Tools with Clang. The PS5 engine also needs a processor
with AVX2 and downloads about 1 GB the first time.

```powershell
git clone https://github.com/Rajinder798/BothGen.git
cd BothGen
.\open-app.bat
```

1. Press **Engines** and build the PS4 or the PS5 engine. This takes a while; do not play meanwhile.
2. Press **Add a game** and choose the folder of your own, already decrypted dump.
3. Press **Play**.

God of War III also needs a file from cuesta4's release; see [PS4 games](docs/play-game.md). If something goes
wrong, each game's logs are in `build/play/<title ID>/`. Please do not attach game files to an issue.

## Which parts are ours

BothGen stands on the work of others. The engines do the hardest part, and they are not this project's:

| Part | Made by |
| --- | --- |
| PS4 engine | [shadPS4](https://github.com/shadps4-emu/shadPS4), with this project's own patches in `research/shadps4` |
| Ideas, rules and game fixes for God of War III | [cuesta4's fork of shadPS4](https://github.com/cuesta4/shadPS4/tree/eltutz) |
| PS5 engine and its Astro Bot settings | [Jetsku's fork](https://github.com/Jetsku/KytyPS5) of [KytyPS5](https://github.com/KytyPS5/KytyPS5), based on Kyty by InoriRus, with small patches in `research/ps5` |
| The app, launcher, automatic settings, frame generation, build recipes and tests | This project |

It began as a study of the [God of War III PC runtime](https://github.com/FelipePrado0/gow3_pc). Rajinder
Singh directs the project and tests it on real hardware; much of the code is written with AI coding tools.

The repository also has a small tool of its own that inspects PS4 program files, and research with homebrew
programs. They are separate from the engines above; see [development](docs/development.md) and the
[execution plan](docs/plan.md).

## What comes next

1. A steady 30 FPS in Astro Bot. The graphics card and its heat are the limit now.
2. Upscaling: Astro Bot has a choice of three sizes and sharpening, which are being tested. Then the PS4 engine.
3. More games, and tests on other people's PCs.
4. The licence audit, and then a setup that can be shared.

There are no dates, and some games may never run well on a 4 GB card.

## Documentation

| Topic | Details |
| --- | --- |
| Playing | [PS4 games and the app](docs/play-game.md), [PS5 engine](docs/ps5-engine.md), [frame generation](docs/frame-generation.md), [installed app](docs/installer.md), [what to test next](docs/next-test.md) |
| Direction | [Product vision](docs/product-vision.md), [execution plan](docs/plan.md), [roadmap](docs/roadmap.md), [architecture](docs/architecture.md) |
| Building and tests | [Development](docs/development.md), [pinned baseline](docs/upstream-baseline.md), [rules for contributors](AGENTS.md) |
| Licences and release | [Licensing](docs/licensing.md), [release audit](docs/release-audit.md), [engine link inventory](docs/engine-link-inventory.md) |
| Homebrew research | [Startup](docs/startup-research.md), [services](docs/homebrew-services.md), [video](docs/videoout-research.md), [input](docs/pad-research.md), [audio](docs/audio-research.md), [live AV](docs/live-av-research.md), [DualSense](docs/dualsense-verification.md) |

Until 29 December 2026 the project was called PS4 Runtime. Older records, some file names and the program folders
keep the name `ps4-runtime`.

## License

Copyright (C) 2026 Rajinder Singh.

BothGen's original code, build scripts, configuration and documentation are
free software: you can redistribute and/or modify them under the GNU General
Public License as published by the Free Software Foundation, either version 2
of the License, or (at your option) any later version (`GPL-2.0-or-later`).

This project is distributed without any warranty, including the implied
warranties of merchantability or fitness for a particular purpose. See
[LICENSE](LICENSE) for the full terms and [licensing and third-party boundaries](docs/licensing.md)
for contribution and distribution guidance. Third-party material retains its
own copyright notices and license terms.
