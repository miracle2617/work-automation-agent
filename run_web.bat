@echo off
rem 문서 자동화 에이전트 웹 화면 실행 (Windows) - 더블클릭하세요.
rem 처음 실행하면 .venv 를 만들고 필요한 패키지를 설치합니다. 끝내려면 이 창을 닫거나 Ctrl+C.
chcp 65001 >nul
cd /d "%~dp0"

set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" 2>nul
if errorlevel 1 (
  echo Python 3.11 이상이 필요합니다: https://www.python.org/downloads/
  echo 설치할 때 "Add python.exe to PATH" 를 체크하세요.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo 가상환경^(.venv^)을 만드는 중...
  %PY% -m venv .venv
  if errorlevel 1 ( pause & exit /b 1 )
)

".venv\Scripts\python.exe" -c "import starlette, uvicorn, multipart, anthropic, pptx, openpyxl, docx, mcp" 2>nul
if errorlevel 1 (
  echo 필요한 패키지를 설치하는 중... ^(처음 한 번, 몇 분 걸릴 수 있습니다^)
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 ( pause & exit /b 1 )
)

if not exist ".env" copy ".env.example" ".env" >nul

set "PYTHONPATH=src"
".venv\Scripts\python.exe" -m agent web --open %*
pause
