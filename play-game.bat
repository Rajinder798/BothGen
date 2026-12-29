@echo off
rem SPDX-FileCopyrightText: 2026 Rajinder Singh
rem SPDX-License-Identifier: GPL-2.0-or-later
rem Drop a PS4 game folder on this file, or double-click it to replay the last one.
setlocal
set "RUN=python"
where py >nul 2>nul && set "RUN=py -3"
%RUN% "%~dp0tools\play_game.py" %*
pause
