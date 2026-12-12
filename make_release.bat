@echo off
rem Makes the FO4RGE download for your mod page: builds FO4RGE.exe, then zips the folder
rem WITHOUT your own projects, tool paths and settings. Result: release\FO4RGE <date>.zip
setlocal
cd /d "%~dp0"
call "%~dp0build_exe.bat" nopause || goto fail
if not exist "%~dp0FO4RGE.exe" goto fail
set "STAGE=%TEMP%\fo4rge_release\FO4RGE"
if exist "%TEMP%\fo4rge_release" rmdir /s /q "%TEMP%\fo4rge_release"
mkdir "%STAGE%"
rem robocopy: exit codes below 8 mean success
robocopy "%~dp0." "%STAGE%" /e /njh /njs /ndl /nfl /np ^
  /xd projects release __pycache__ _menuscan build ^
  /xf tools.toml look.json menus_cache.txt menus_cache.txt.* probe.bat probe_pynifly.py probe_report.txt make_release.bat version_info.txt *.pyc
if errorlevel 8 goto fail
mkdir "%STAGE%\projects"
for /f %%d in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set "TODAY=%%d"
if not exist "%~dp0release" mkdir "%~dp0release"
set "ZIP=%~dp0release\FO4RGE %TODAY%.zip"
if exist "%ZIP%" del "%ZIP%"
rem Windows' own tar writes the zip with / in its paths, which every unzip tool reads
rem (Compress-Archive writes \, which some tools unpack as flat files)
tar -a -c -f "%ZIP%" -C "%TEMP%\fo4rge_release" FO4RGE || goto fail
rmdir /s /q "%TEMP%\fo4rge_release"
echo.
echo Done: %ZIP%
echo It has FO4RGE.exe and the guide, without your projects, tools.toml or look.json.
pause
exit /b 0
:fail
echo Making the release failed: see the messages above.
pause
exit /b 1
