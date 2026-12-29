@echo off
rem SPDX-FileCopyrightText: 2026 Rajinder Singh
rem SPDX-License-Identifier: GPL-2.0-or-later
rem Builds the PS5 engine (KytyPS5, a separate GPL-2.0 project) from its public source.
rem Safe to run again after an interruption.
setlocal
cd /d "%~dp0"
set "VSROOT="
rem Run from its own folder: cmd mishandles a quoted path containing "(x86)" inside for /f.
pushd "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer" 2>nul && (
  for /f "usebackq delims=" %%I in (`.\vswhere.exe -products * -latest -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%I"
  popd
)
if not defined VSROOT set "VSROOT=%ProgramFiles(x86)%\Microsoft Visual Studio\2022\BuildTools"
if not exist "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat" (
  echo Visual Studio C++ Build Tools were not found.
  goto end
)
call "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat" >nul
set "PATH=%VSROOT%\VC\Tools\Llvm\x64\bin;%~dp0build\tools\ninja-1.13.2;%~dp0build\tools\cmake\cmake-4.4.4-windows-x86_64\bin;%PATH%"
set "RUN=python"
where py >nul 2>nul && set "RUN=py -3"
%RUN% tools\build_ps5_engine.py %*
if errorlevel 1 (echo. & echo The build stopped. Your PS4 engines are unchanged.) else (echo Now drop a PS5 game folder on play-game.bat)
:end
pause
