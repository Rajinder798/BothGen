; SPDX-FileCopyrightText: 2026 Rajinder Singh
; SPDX-License-Identifier: GPL-2.0-or-later
; Built by tools/build_installer.py. Installs for one user, without administrator rights.
Unicode true
ManifestDPIAware true
SetCompressor /SOLID lzma
RequestExecutionLevel user

!include MUI2.nsh
!include x64.nsh
!include WinVer.nsh
!include LogicLib.nsh

; The folders and this key keep the name from before BothGen, so updates find what is there.
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\ps4-runtime"
!define DATA "$LOCALAPPDATA\ps4-runtime"
!define APP '"$INSTDIR\python\pythonw.exe" "$INSTDIR\tools\game_app.py"'

Name "BothGen"
OutFile "${OUTPUT}"
BrandingText "BothGen ${VERSION}"
; Fixed on purpose: updating and removing delete the program folders in here.
InstallDir "$LOCALAPPDATA\Programs\ps4-runtime"

!define MUI_ICON "app.ico"
!define MUI_UNICON "app.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "side.bmp"
!define MUI_WELCOMEPAGE_TITLE "Install BothGen"
!define MUI_WELCOMEPAGE_TEXT "This installs the app and its PS4 engine for you. It needs nothing else, and your games and saves are not changed.$\r$\n$\r$\nThis is a test build for your own computer. Do not share it: the check of the licences inside is not finished."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Open BothGen"
!define MUI_FINISHPAGE_RUN_FUNCTION OpenApp
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "BothGen"
VIAddVersionKey "FileDescription" "BothGen setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "2026 Rajinder Singh"

Var Project

Function OpenApp
  SetOutPath "$INSTDIR"
  Exec '${APP}'
FunctionEnd

; A program that runs cannot be opened for writing, so this finds an open app or game.
!macro CLOSED un
Function ${un}Closed
  again:
  StrCpy $1 ""
  ${If} ${FileExists} "$INSTDIR\python\pythonw.exe"
    ClearErrors
    FileOpen $0 "$INSTDIR\python\pythonw.exe" a
    ${If} ${Errors}
      StrCpy $1 "yes"
    ${Else}
      FileClose $0
    ${EndIf}
  ${EndIf}
  ${If} ${FileExists} "$INSTDIR\engine\shadPS4.exe"
    ClearErrors
    FileOpen $0 "$INSTDIR\engine\shadPS4.exe" a
    ${If} ${Errors}
      StrCpy $1 "yes"
    ${Else}
      FileClose $0
    ${EndIf}
  ${EndIf}
  ${If} $1 == "yes"
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "BothGen is still open. Close the game and the app, wait about 15 seconds, then choose Retry." /SD IDCANCEL IDRETRY again
    SetErrorLevel 3
    Abort
  ${EndIf}
FunctionEnd
!macroend
!insertmacro CLOSED ""
!insertmacro CLOSED "un."

; The engine needs these files of Microsoft's; most PCs with games have them.
Function CheckRuntime
  ${DisableX64FSRedirection}
  ${IfNot} ${FileExists} "$SYSDIR\msvcp140_atomic_wait.dll"
  ${OrIfNot} ${FileExists} "$SYSDIR\vcruntime140_1.dll"
    MessageBox MB_YESNO|MB_ICONINFORMATION "Games also need Microsoft's Visual C++ files, which this PC does not have. Open Microsoft's download now?$\r$\n$\r$\nYou can install them before or after this." /SD IDNO IDNO skip
    ExecShell "open" "https://aka.ms/vs/17/release/vc_redist.x64.exe"
    skip:
  ${EndIf}
  ${EnableX64FSRedirection}
FunctionEnd

; Offer the games and saves of a project folder, once. Nothing there is moved.
Function FindProject
  StrCpy $Project ""
  ${If} ${FileExists} "${DATA}\play\*.*"
    Return
  ${EndIf}
  ${If} ${FileExists} "${DATA}\data-folder.txt"
    ; Written by an earlier setup. Ask again only when that folder is gone.
    FileOpen $0 "${DATA}\data-folder.txt" r
    FileReadUTF16LE $0 $1
    FileClose $0
    ${If} ${FileExists} "$1\*.*"
      Return
    ${EndIf}
  ${EndIf}
  GetFullPathName $1 "$EXEDIR\..\.."
  ${IfNot} ${FileExists} "$1\tools\game_app.py"
    StrCpy $1 "C:\ps4-runtime"
  ${EndIf}
  ${If} ${FileExists} "$1\tools\game_app.py"
  ${AndIf} ${FileExists} "$1\build\play\*.*"
    MessageBox MB_YESNO|MB_ICONQUESTION "You already have games and saves in $1.$\r$\n$\r$\nUse them in the installed app? They stay where they are." /SD IDYES IDNO no
    StrCpy $Project $1
    no:
  ${EndIf}
FunctionEnd

Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "BothGen needs 64-bit Windows 10 or 11." /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\ps4-runtime"
  Call Closed
  Call FindProject
FunctionEnd

Section
  Call Closed
  Call CheckRuntime
  ; Only the program's own folders. installed.json comes last, so a setup that was cut short shows.
  Delete "$INSTDIR\installed.json"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\tools"
  RMDir /r "$INSTDIR\engine"
  RMDir /r "$INSTDIR\framegen"
  SetOutPath "$INSTDIR"
  ClearErrors
  File /r /x installed.json "${STAGE}\*.*"
  File "${STAGE}\installed.json"
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONSTOP "Some files could not be written. Close other programs, check that the disk has space, and run this setup again." /SD IDOK
    SetErrorLevel 4
    Abort
  ${EndIf}
  CreateDirectory "${DATA}"
  ${If} $Project != ""
    FileOpen $0 "${DATA}\data-folder.txt" w
    FileWriteUTF16LE /BOM $0 $Project
    FileClose $0
  ${ElseIf} ${FileExists} "${DATA}\data-folder.txt"
    FileOpen $0 "${DATA}\data-folder.txt" r
    FileReadUTF16LE $0 $1
    FileClose $0
    ${IfNot} ${FileExists} "$1\*.*"
      Delete "${DATA}\data-folder.txt"
    ${EndIf}
  ${EndIf}
  WriteUninstaller "$INSTDIR\uninstall.exe"
  ; The name before 0.5.0.
  Delete "$SMPROGRAMS\ps4-runtime.lnk"
  Delete "$DESKTOP\ps4-runtime.lnk"
  CreateShortcut "$SMPROGRAMS\BothGen.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\tools\game_app.py"' "$INSTDIR\app.ico" 0 SW_SHOWNORMAL "" "Play your games"
  CreateShortcut "$DESKTOP\BothGen.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\tools\game_app.py"' "$INSTDIR\app.ico" 0 SW_SHOWNORMAL "" "Play your games"
  WriteRegStr HKCU "${KEY}" "DisplayName" "BothGen"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "Publisher" "Rajinder Singh"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\app.ico"
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${KEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${KEY}" "EstimatedSize" ${SIZE_KB}
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
SectionEnd

Function un.onInit
  Call un.Closed
FunctionEnd

Section "Uninstall"
  Delete "$SMPROGRAMS\BothGen.lnk"
  Delete "$DESKTOP\BothGen.lnk"
  Delete "$SMPROGRAMS\ps4-runtime.lnk"
  Delete "$DESKTOP\ps4-runtime.lnk"
  Delete "$INSTDIR\installed.json"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\tools"
  RMDir /r "$INSTDIR\engine"
  RMDir /r "$INSTDIR\framegen"
  Delete "$INSTDIR\app.ico"
  Delete "$INSTDIR\about.txt"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${KEY}"
  DetailPrint "Your games and saves were kept."
SectionEnd
