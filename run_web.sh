#!/usr/bin/env sh
# 문서 자동화 에이전트 웹 화면 실행 (Mac / Linux)
#   처음 실행하면 .venv 를 만들고 필요한 패키지를 설치합니다. 끝내려면 Ctrl+C.
cd "$(dirname "$0")" || exit 1

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
  echo "Python 3.11 이상이 필요합니다: https://www.python.org/downloads/"
  exit 1
fi

if [ ! -d .venv ]; then
  echo "가상환경(.venv)을 만드는 중..."
  "$PY" -m venv .venv || exit 1
fi
. .venv/bin/activate

if ! python -c "import starlette, uvicorn, multipart, anthropic, pptx, openpyxl, docx, mcp" 2>/dev/null; then
  echo "필요한 패키지를 설치하는 중... (처음 한 번, 몇 분 걸릴 수 있습니다)"
  python -m pip install -r requirements.txt || exit 1
fi

[ -f .env ] || cp .env.example .env

PYTHONPATH=src exec python -m agent web --open "$@"
