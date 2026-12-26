@echo off
setlocal
pushd "%~dp0"
where uv >nul 2>nul
if errorlevel 1 (
  echo Please install uv first. See https://docs.astral.sh/uv/
  pause
  popd
  exit /b 1
)
uv run --frozen python main.py
set "result=%errorlevel%"
if not "%result%"=="0" pause
popd
exit /b %result%
