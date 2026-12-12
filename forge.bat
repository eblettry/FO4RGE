@echo off
rem Runs forge.py with Python 3.11+ if installed, otherwise with the Python inside Blender.
setlocal
where python >nul 2>nul && (python -c "import tomllib" >nul 2>nul && (python "%~dp0forge.py" %* & goto :eof))
for /f "usebackq tokens=1,* delims==" %%a in (`findstr /b /c:"blender" "%~dp0tools.toml"`) do set BL=%%b
set BL=%BL:'=%
for /f "tokens=* delims= " %%x in ("%BL%") do set BL=%%x
for %%d in ("%BL%") do set BLDIR=%%~dpd
for /d %%v in ("%BLDIR%*") do if exist "%%v\python\bin\python.exe" set PY=%%v\python\bin\python.exe
if not defined PY (echo Could not find Python. Install Python 3.11+ or check blender in tools.toml & exit /b 1)
"%PY%" "%~dp0forge.py" %*
