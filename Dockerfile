# 문서 자동화 에이전트 웹 서버
#   docker build -t doc-agent .
#   docker run -p 8000:8000 -e ANTHROPIC_API_KEY=... -e AGENT_WEB_TOKEN=비밀번호 -v doc-agent-data:/data doc-agent
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src \
    AGENT_OUTPUT_DIR=/data \
    AGENT_WEB_HOST=0.0.0.0 \
    AGENT_WEB_PORT=8000

# LibreOffice + poppler: 브라우저 미리보기용, Noto CJK: 한글 글꼴
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libreoffice-impress libreoffice-writer libreoffice-calc poppler-utils fonts-noto-cjk \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY src ./src
COPY design_packs ./design_packs
COPY workflows ./workflows

RUN useradd --create-home --uid 1000 agent && mkdir -p /data && chown agent /data
USER agent
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\") or os.environ[\"AGENT_WEB_PORT\"]}/api/config',timeout=4)"

CMD ["python", "-m", "agent", "web"]
