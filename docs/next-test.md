# What to test next

Written on 29 December 2026, after setup 0.4.0 was made. That setup and its icon still have the old
name, ps4-runtime; the next one is called BothGen.

## A. The installed app

1. Close the game and the app, and wait 15 seconds.
2. Run `C:\ps4-runtime\build\installer\ps4-runtime-setup.exe`. It updates the installed app and keeps
   the games, saves and settings.
3. Start **ps4-runtime** from the desktop icon and play 5 minutes. Check that the last save is there,
   and that the upper left corner of the game counts to about 120.

## B. The PS5 engine

1. In the app from `open-app.bat`: **Engines**, PS5 engine, **Build**. Do not play while it builds.
2. If it stops with an error, take a screenshot.

## C. The app, not tested yet

1. **All sessions** lists the sessions with FPS and freezes.
2. **Saves**: restore the copy from before the session, start the game and check that the earlier
   save is there. Then restore the newest copy.
3. **Keyboard**: change one key and try it in the game. Give a button a key that another button
   uses; the two should swap. **Reset keys** puts everything back.
4. **Add a game** opens Windows' folder window in front of the app. Cancel is enough.

## What to report

Say "check" and mention anything that looked or felt wrong, and where.
