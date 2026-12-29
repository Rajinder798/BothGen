# The installed app

`BothGen-setup.exe` installs the app window, this project's PS4 engine and a private copy of
Python for one Windows user, without administrator rights. It adds a Start menu and a desktop
shortcut, and an entry in Windows' list of installed apps.

**It is for the owner's own computer only.** The [release audit](release-audit.md) of the engine and
its libraries is not finished, so the setup must not be published or given to others. It is made
under `build/`, which Git ignores.

## Where things go

The folders keep the project's old name, so an update finds the saves and settings that are there.

| What | Where |
| --- | --- |
| Program | `%LocalAppData%\Programs\ps4-runtime` |
| Saves, settings, shader cache, history | `%LocalAppData%\ps4-runtime\play` |
| Or, when linked to a project folder | its `games` and `build\play`, used in place |

Setup offers the link when it runs from a project's `build\installer`, or finds `C:\ps4-runtime`.
The answer is kept in `%LocalAppData%\ps4-runtime\data-folder.txt`. If that folder is later gone, the
app says so and does not start with an empty list. Running setup again asks for a new place.

Updating is running a newer setup. It replaces only the `python`, `tools`, `engine` and `framegen` folders of
the program, and refuses while the app or a game is open. Removing the app keeps games and saves.

## Build it

`tools/build_installer.py` needs NSIS 3 and an engine from `build-engine.bat` that matches the
present source; it checks the engine against its build record. Python comes from python.org with a
pinned SHA-256 in `config/installer.json`. Its sigstore signature was checked once, by hand.

## Tested

On 29 December 2026 on the owner's Windows PC: installing, the link to `C:\ps4-runtime`, and a
35-minute session of God of War III Remastered with the installed engine. Updating and removing
have not been tried there. Version 0.4.0 has engine layer 17 and frame
generation, which were played from the project folder. Updating from 0.3.0 to it, playing with a
stand-in engine and removing were tried under Wine only.

Before that under Wine 9: silent and normal install, start with the
bundled Python, starting a stand-in engine with the right arguments, refusing to update while the
app or the game is open, updating, the link to a project folder and its loss, choosing a folder, and
removing with the saves kept. Wine lacks `CopyFile2`, so a replacement was used for that test only.

## Missing before others can use it

- The licence audit, and the sources that must go with the engine.
- `God_of_War_III_Remastered.xml`: it comes from cuesta4's release and is found through the linked
  project. Without it, God of War III does not start in a new installation.
- A signature. Without one, Windows warns about an unknown publisher.
- Microsoft's Visual C++ files are only checked for; setup opens their download page if needed.
- The PS5 engine, and engine updates from inside the installed app.
