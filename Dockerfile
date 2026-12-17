# 문서 자동화 에이전트 웹 서버
#   docker build -t doc-agent .
#   docker run -p 8000:8000 -e ANTHROPIC_API_KEY=... -e AGENT_WEB_TOKEN=비밀번호 -v doc-agent-data:/data doc-agent
# 호스팅(Render·Railway·Fly.io·Cloud Run)이 넘겨주는 PORT 환경 변수를 그대로 씁니다.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LANG=C.UTF-8 \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app/src \
    AGENT_OUTPUT_DIR=/data \
    AGENT_WEB_HOST=0.0.0.0 \
    PORT=8000

# Python 3.12, LibreOffice + poppler(브라우저 미리보기), Noto CJK(한글 글꼴)
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      python3 python3-venv ca-certificates \
      libreoffice-impress libreoffice-writer libreoffice-calc poppler-utils fonts-noto-cjk \
 && rm -rf /var/lib/apt/lists/* \
 && python3 -m venv /opt/venv

WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY src ./src
COPY design_packs ./design_packs
COPY workflows ./workflows

RUN useradd --create-home --uid 10001 agent && mkdir -p /data && chown agent /data
USER agent
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/config' % (os.environ.get('AGENT_WEB_PORT') or os.environ.get('PORT') or 8000), timeout=4)"

CMD ["python", "-m", "agent", "web"]
