@echo off
rem Builds FO4RGE.exe (the FO4RGE window) in this folder. Needs Python 3.11+ from python.org, once.
setlocal
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopy
%PY% -c "import sys, tkinter, tomllib; assert sys.version_info >= (3, 11)" >nul 2>nul || goto nopy
echo Installing PyInstaller (once)...
%PY% -m pip install --upgrade --quiet pyinstaller || goto fail
echo Building FO4RGE.exe, this takes a minute...
set "ICON="
if exist "%~dp0fo4rge.ico" set ICON=--icon "%~dp0fo4rge.ico"
if exist "%~dp0version_info.txt" set ICON=%ICON% --version-file "%~dp0version_info.txt"
rem one folder, not one file: a one-file exe unpacks itself to a temp folder each start, which
rem antivirus programs (and Nexus's upload scan) often flag as suspicious
set "DIST=%TEMP%\forge_exe_build\dist"
if exist "%DIST%" rmdir /s /q "%DIST%"
%PY% -m PyInstaller --noconfirm --onedir --windowed %ICON% --name FO4RGE --distpath "%DIST%" --workpath "%TEMP%\forge_exe_build" --specpath "%TEMP%\forge_exe_build" forge_gui.py || goto fail
if exist "%~dp0FO4RGE.exe" del /q "%~dp0FO4RGE.exe" || goto fail
if exist "%~dp0_internal" rmdir /s /q "%~dp0_internal"
rem robocopy, not move: move can't take a folder from the temp drive to another drive
robocopy "%DIST%\FO4RGE" "%~dp0." /e /move /njh /njs /ndl /nfl /np >nul
if errorlevel 8 goto fail
echo.
echo Done: FO4RGE.exe and its _internal folder are in this folder. Keep them here, next to
echo forge.py, stages, forgelib and projects.
if /i not "%~1"=="nopause" pause
exit /b 0
:nopy
echo Python 3.11 or newer is needed to BUILD the exe, just this once.
echo Get it from python.org/downloads and tick "Add python.exe to PATH" in the installer,
echo then run build_exe.bat again. FO4RGE.exe itself doesn't need Python afterwards.
pause
exit /b 1
:fail
echo Build failed: see the messages above.
pause
exit /b 1
