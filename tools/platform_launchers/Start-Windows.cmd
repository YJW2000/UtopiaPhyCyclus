@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "BANK_DIR=%~dp0"
if not exist "%BANK_DIR%tools\platform_launchers\launch.py" set "BANK_DIR=%~dp0..\..\"
set "ENTRY=%BANK_DIR%tools\platform_launchers\launch.py"
if not exist "%ENTRY%" (
    echo Extract the complete question bank ZIP before starting.
    exit /b 1
)
if "%UTOPIA_MANAGED_PYTHON%"=="1" goto :managed
set "PROBE=import struct,sys; sys.exit(not (sys.implementation.name=='cpython' and (3,10) <= sys.version_info[:2] <= (3,12) and struct.calcsize('P')==8))"
if exist "%BANK_DIR%.venv\Scripts\python.exe" (
    "%BANK_DIR%.venv\Scripts\python.exe" -I -c "%PROBE%" >nul 2>&1 && goto :venv
)
for %%V in (3.12 3.11 3.10) do (
    py -%%V -I -c "%PROBE%" >nul 2>&1 && (
        py -%%V "%ENTRY%" %*
        goto :done
    )
)
for /f "delims=" %%P in ('where.exe python.exe 2^>nul') do (
    rem Skip the Microsoft Store redirect alias.
    if /i not "%%~dpP"=="%LOCALAPPDATA%\Microsoft\WindowsApps\" (
        "%%P" -I -c "%PROBE%" >nul 2>&1 && (
            "%%P" "%ENTRY%" %*
            goto :done
        )
    )
)
:managed
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%BANK_DIR%tools\platform_launchers\bootstrap-windows.ps1" %*
goto :done
:venv
"%BANK_DIR%.venv\Scripts\python.exe" "%ENTRY%" %*
:done
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" if "%~1"=="" pause
exit /b %RESULT%
