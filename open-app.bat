@echo off
rem SPDX-FileCopyrightText: 2026 Rajinder Singh
rem SPDX-License-Identifier: GPL-2.0-or-later
rem Opens the app window. pyw and pythonw run without leaving a console open.
where pyw >nul 2>nul
if errorlevel 1 (start "" pythonw "%~dp0tools\game_app.py") else (start "" pyw -3 "%~dp0tools\game_app.py")
