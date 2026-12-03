@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "BANK_DIR=%~dp0"
if not exist "%BANK_DIR%tools\platform_launchers\launch.py" set "BANK_DIR=%~dp0..\..\"
set "ENTRY=%BANK_DIR%tools\platform_launchers\launch.py"
if not exist "%ENTRY%" goto :missing
if exist "%BANK_DIR%.venv\Scripts\python.exe" goto :venv
for %%V in (3.12 3.11 3.10) do (
    py -%%V -c "import sys; sys.exit(sys.maxsize.bit_length() != 63)" >nul 2>&1 && (
        py -%%V "%ENTRY%" %*
        goto :done
    )
)
where python >nul 2>&1 || goto :missing_python
python "%ENTRY%" %*
goto :done
:venv
"%BANK_DIR%.venv\Scripts\python.exe" "%ENTRY%" %*
goto :done
:missing_python
echo Install 64-bit Python 3.12 from python.org and run this launcher again.
goto :failed
:missing
echo Extract the complete question bank ZIP before starting.
:failed
pause
exit /b 1
:done
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
