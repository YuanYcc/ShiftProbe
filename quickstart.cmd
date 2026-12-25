@echo off
setlocal
pushd "%~dp0" || exit /b 1
set PYTHONUTF8=1
for %%V in (3.12 3.11 3.13 3.14) do (
    py -%%V -c "import sys; sys.exit(sys.maxsize < 2**32)" >nul 2>&1
    if not errorlevel 1 (
        py -%%V quickstart.py
        goto done
    )
)
python quickstart.py
:done
set "result=%ERRORLEVEL%"
if "%result%"=="0" (echo Done. See artifacts\reports) else (echo Setup or demo failed. See README.md)
popd
if "%~1"=="" pause
exit /b %result%
