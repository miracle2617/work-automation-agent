# Work Automation Agent

Relay처럼 앱·웹사이트·API를 연결해 반복 업무를 자동화하는 Python 기반 업무 자동화 에이전트 스타터 프로젝트입니다.

엑셀·파워포인트·워드 문서, 회의록, Gmail, 네이버메일, 임의 REST API, Zapier 웹훅을 하나의 커넥터 인터페이스로 다룹니다. 새 앱은 커넥터 클래스 하나를 추가하는 방식으로 확장합니다.

## ✨ 자연어 문서 자동화 에이전트 — PPT·엑셀·워드 생성·저장·편집

프롬프트 한 줄이면 Claude가 내용을 기획하고, 에이전트가 실제 Office 파일(.pptx / .xlsx / .docx)을 만들어 `output/`에 저장합니다. 이미 있는 파일도 말로 고칠 수 있습니다.

### 설치

```bash
pip install -r requirements.txt   # Python 3.11+ (엑셀 MCP 서버 포함)
ant auth login                    # 또는 .env에 ANTHROPIC_API_KEY 설정
```

### 사용 예

```bash
# 만들기 — 형식은 요청을 보고 자동 선택
PYTHONPATH=src python -m agent make "2026년 3분기 영업 실적 보고 PPT. 매출 15% 성장, 신규 고객 120곳"
PYTHONPATH=src python -m agent make "투자자 대상 IR 발표" --design ppt-goldman-ir-deck
PYTHONPATH=src python -m agent make "고급스러운 다크 톤으로 신제품 런칭 키노트"      # 느낌만 말해도 팩 자동 선택
PYTHONPATH=src python -m agent make "사내 재택근무 운영 지침 보고서" -f docx

# 엑셀 — 함수를 몰라도 한 줄로 피벗·차트·대시보드
PYTHONPATH=src python -m agent make "이 판매 데이터로 지역·제품별 피벗과 월별 추이 차트, 슬라이서가 있는 대시보드" -i sales.csv
PYTHONPATH=src python -m agent edit 매출.xlsx "담당자별 합계 피벗 만들고, 목표 미달 행은 빨간색으로 표시해줘"

# 기존 파일 편집 (원본은 output/backups/ 에 자동 백업)
PYTHONPATH=src python -m agent edit 보고서.docx "2장 끝에 예산 요약 표를 추가하고 '가나다'를 '라마바'로 바꿔줘"
PYTHONPATH=src python -m agent edit 발표.pptx "5번 슬라이드 차트를 최신 수치로 바꾸고 마지막 장은 삭제해줘"

# 대화형: 만들고 이어서 수정
PYTHONPATH=src python -m agent chat
요청> /디자인 ppt-swiss-editorial-bold
요청> 신입사원 온보딩 교육 자료 만들어줘
요청> 3번째 슬라이드에 첫 주 일정표를 표로 넣어줘
요청> /열기 ~/Documents/예산.xlsx
요청> 부서별 예산 대비 실적 대시보드 시트 추가해줘

# 디자인 팩 둘러보기
PYTHONPATH=src python -m agent designs            # 60개 목록
PYTHONPATH=src python -m agent designs 다크 IR     # 검색
PYTHONPATH=src python -m agent designs --gallery  # 미리보기 이미지 갤러리 HTML

# API 키 없이 시험 (예시 내용)
PYTHONPATH=src python -m agent make "신제품 런칭" --offline -f pptx --design ppt-glassmorphism
```

### 🌐 웹사이트로 쓰기

명령어 없이 브라우저에서 쓰는 화면도 들어 있습니다.

**가장 쉬운 방법: 실행 파일 더블클릭** (Python 3.11 이상만 설치돼 있으면 됩니다)

| PC | 실행 |
|---|---|
| Windows | 폴더에서 `run_web.bat` 더블클릭 |
| Mac / Linux | 터미널에서 `./run_web.sh` |

처음 실행할 때는 `.venv` 가상환경을 만들고 필요한 패키지를 설치합니다. 몇 분 걸릴 수 있습니다. 설치가 끝나면 서버가 뜨고 브라우저가 자동으로 열립니다. 실제 내용을 쓰게 하려면 함께 만들어진 `.env` 파일의 `ANTHROPIC_API_KEY=` 뒤에 키를 넣고 다시 실행하세요. 키가 없으면 예시 모드로 동작합니다. 끝낼 때는 실행 창을 닫거나 Ctrl+C를 누르세요.

직접 명령으로 실행하려면:

```bash
PYTHONPATH=src python -m agent web --open                    # Mac / Linux
$env:PYTHONPATH="src"; python -m agent web --open            # Windows PowerShell
```

8000 포트를 이미 쓰고 있으면 8001, 8002… 중 빈 포트로 자동으로 뜹니다. 실제 주소는 실행 창에 표시됩니다.

| 화면 기능 | 내용 |
|---|---|
| 채팅으로 만들기·고치기 | 요청을 적으면 진행 상황(디자인 팩 읽는 중 → 파워포인트 작성 → 저장…)이 실시간으로 보이고, 끝나면 파일 카드에서 **보기·받기**. "3번 슬라이드 제목 바꿔줘"처럼 이어서 수정 |
| 형식·디자인 선택 | PPT/엑셀/워드 칩, 디자인 팩 60종 갤러리(미리보기 이미지·검색·분류) |
| 파일 올리기 | 버튼 또는 끌어다 놓기. pptx·xlsx·docx는 **편집 대상**, csv·pdf·txt·md·json은 **참고 자료**. 수정 전 원본은 자동 백업 |
| 미리보기 | 서버에 LibreOffice가 있으면 만든 문서를 페이지 이미지로 바로 확인 |
| 예시 모드 | API 키가 없어도 템플릿과 예시 내용으로 동작(화면에서 켜고 끄기) |
| 대화 보관 | 사용자마다 따로 작업 폴더와 대화가 유지되고 새로고침해도 이어짐. "새 대화"로 정리 |

**인터넷에 공개하기** (다른 사람이 쓰게 하려면 반드시 비밀번호를 거세요)

```bash
# 1) Docker (미리보기용 LibreOffice·한글 글꼴 포함)
docker build -t doc-agent .
docker run -d -p 8000:8000 \
  -e ANTHROPIC_API_KEY=sk-ant-... -e AGENT_WEB_TOKEN=접속비밀번호 \
  -v doc-agent-data:/data doc-agent

# 2) 직접 실행
AGENT_WEB_TOKEN=접속비밀번호 PYTHONPATH=src python -m agent web --host 0.0.0.0 --port 8000
```

**웹사이트 주소 받기 — Render에 배포 (무료로 시작)**

저장소에 들어 있는 `render.yaml`로 몇 번의 클릭만에 `https://doc-agent-xxxx.onrender.com` 같은 주소를 받을 수 있습니다.

1. https://render.com 에 GitHub 계정으로 가입하고, Render가 이 저장소에 접근하도록 허용합니다.
2. 대시보드에서 **New → Blueprint**를 누르고 `work-automation-agent` 저장소를 고릅니다. 이 작업 브랜치를 아직 main에 합치지 않았다면 브랜치도 고르세요.
3. `ANTHROPIC_API_KEY`(Claude API 키)와 `AGENT_WEB_TOKEN`(접속 비밀번호)을 입력하고 **Apply**를 누릅니다.
4. 처음 빌드는 10분 안팎 걸립니다. 끝나면 서비스 화면 위쪽에 주소가 나옵니다. 그 주소를 열고 비밀번호를 넣으면 됩니다.

무료 플랜의 제약은 다음과 같습니다.
- 15분 동안 아무도 쓰지 않으면 잠들고, 다시 열 때 1분쯤 걸립니다.
- 재배포하거나 다시 시작하면 서버에 있던 파일이 지워집니다. 만든 파일은 그때그때 내려받으세요.
- 메모리가 512MB라 한 번에 한 작업씩 처리합니다.

여러 명이 함께 쓰려면 Render에서 플랜을 Standard(2GB) 이상으로 올리고 Disk를 붙여 `/data`에 연결하세요. 그러면 동시 작업과 파일 보관이 가능합니다.

Railway·Fly.io·Cloud Run처럼 Dockerfile로 배포하는 다른 서비스에도 그대로 올릴 수 있습니다. 서비스가 넘겨주는 `PORT` 환경 변수를 자동으로 씁니다. HTTPS는 그 서비스나 앞단의 Nginx·Caddy에서 처리하세요. 주요 설정은 `.env.example`의 "웹 화면" 항목(`AGENT_WEB_TOKEN`, `AGENT_WEB_MODE`, `AGENT_WEB_MAX_JOBS`, `AGENT_WEB_MAX_UPLOAD_MB`, `AGENT_WEB_SESSION_TTL`)에 있습니다. 대화 내용은 서버 메모리에 있어 서버를 다시 시작하면 사라지지만, 파일은 `AGENT_OUTPUT_DIR/web/` 아래에 남습니다.

### 기능

| 영역 | 내용 |
|---|---|
| **PPT 디자인 팩 60종** | [Design Diversity](https://github.com/epoko77-ai/design-diversity)의 PPT 팩 60개 전체 내장(컨설팅·IR·공공기관·테크·럭셔리·에디토리얼·파스텔 등). 팩마다 디자이너가 만든 원본 템플릿 약 20장(표지·요약·이슈트리·차트·로드맵·KPI·마무리…)을 **복제해 내용만 교체**하므로 디자인이 그대로 유지되고, 결과는 모두 편집 가능한 네이티브 PowerPoint 객체(텍스트·표·차트) |
| 디자인 선택 | `--design slug/이름`, 채팅 `/디자인`, 또는 "고급스러운 다크 톤"처럼 느낌만 말하면 Claude가 팩을 검색해 선택. `designs --gallery`로 미리보기 |
| **엑셀 (MCP)** | [excel-mcp-server](https://github.com/haris-musa/excel-mcp-server)의 도구 44개를 Claude가 직접 사용: 피벗 테이블·피벗 차트, 슬라이서·타임라인, 표, 차트 16종, 조건부 서식, 데이터 유효성, 스파크라인, 정렬·중복 제거, 이름 정의, 메모, 수식 추적 등 |
| 엑셀 대시보드 | "대시보드 만들어줘" 한 줄 → 데이터 표 → KPI 카드(수식) → 관점별 피벗 + 피벗 차트 → 슬라이서 연결 → 조건부 서식·스파크라인 → 레이아웃 정리. 복잡한 수식 셀에는 쉬운 설명 메모 |
| 새 문서 생성 | 엑셀: 서식·수식(`=C{row}*D{row}`)·합계·차트 / 워드: 제목 1~3, 목록, 표, 인용, 쪽 번호, 한글 글꼴 / PPT 기본 테마 6종 |
| **편집** | PPT: 텍스트·표·차트 교체(서식 유지), 도형 삭제, 슬라이드 삭제·이동·복제, 노트 / 워드: 찾아 바꾸기, 문단 교체, 블록 삽입·삭제, 표 교체 / 엑셀: MCP 도구 전체. 원본 자동 백업, 작업은 전부 성공할 때만 저장 |
| 참고 자료 | `-i`로 xlsx·csv·docx·pptx·pdf·txt 첨부 → 내용과 숫자를 근거로 작성 |

### 동작 방식

```mermaid
flowchart LR
    U[자연어 요청 + 첨부/편집 파일] --> A[DocumentAgent]
    A <-->|도구 호출| C[Claude]
    A --> G[생성: PPT·엑셀·워드 렌더러]
    A --> P[디자인 팩 60종: 템플릿 슬라이드 복제 + 내용 교체]
    A --> E[편집: PPT·워드 서식 유지 수정]
    A <-->|MCP stdio| X[excel-mcp-server: 피벗·슬라이서·차트·조건부 서식…]
    G & P & E & X --> F[output/*.pptx, *.xlsx, *.docx]
```

- 도구 입력은 Pydantic으로 검증하고, 맞지 않으면 실행하지 않고 오류를 Claude에게 돌려보내 고치게 합니다.
- 디자인 팩으로 만든 뒤 템플릿 예시 문구가 남은 곳은 자동으로 찾아 Claude가 다시 고칩니다.
- 파일 접근은 출력 폴더, 이번 대화에서 만든 파일, 사용자가 연 파일로 제한됩니다. 엑셀 MCP 서버도 그 폴더만 허용합니다.
- 기본 모델 `claude-opus-5-5`(`--model`/`AGENT_MODEL`), 추론 강도 `medium`(`--effort`/`AGENT_EFFORT`). 정책상 거절된 요청은 서버 측 대체 모델(`fallbacks: "default"`)로 자동 재시도합니다.
- 엑셀 MCP는 기본 `auto`(설치돼 있으면 사용). 끄기: `--no-excel-mcp` 또는 `AGENT_EXCEL_MCP=off`. 실행 명령 변경: `EXCEL_MCP_COMMAND="uvx excel-mcp-server"`.
- 팩 글꼴(Pretendard 등)은 PC에 설치돼 있어야 디자인 그대로 보입니다(각 팩 `meta.yaml`에 출처). 
- 코드: `src/agent/ai/` — `doc_agent.py`(에이전트), `packs.py`·`pptx_ops.py`(디자인 팩·PPT 편집), `docx_ops.py`·`edit_tools.py`(편집), `excel_mcp.py`(MCP 연결), `renderers.py`·`specs.py`(생성), `offline.py`, `gallery.py`
- 서드파티: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) (둘 다 MIT)

## 주요 기능

| 영역 | 기능 |
|---|---|
| AI 문서 생성·편집 | 자연어 요청 → PowerPoint(디자인 팩 60종)·Excel(피벗·대시보드, MCP)·Word 생성과 편집 (`make`, `edit`, `chat`, `designs`) |
| 문서 | Excel 읽기·쓰기·표 생성, PowerPoint 슬라이드·표 생성, Word 보고서 생성 |
| 회의록 | 회의 메모/녹취 텍스트를 결정사항·할 일·담당자·기한 구조로 정리하고 Word로 변환 |
| Gmail | Gmail API 검색·읽기·초안 작성·발송 |
| 네이버메일 | IMAP/SMTP 기반 읽기·검색·발송 (앱 비밀번호 사용) |
| 범용 API | 인증 헤더·재시도·타임아웃을 갖춘 REST API 커넥터 |
| Zapier | 전용 연동이 없는 앱을 웹훅으로 연결 |
| 워크플로 | 단계 정의·순차 실행·결과 기록을 지원하는 실행기 |
| CLI | 문서 생성, 커넥터 목록 조회, 워크플로 실행 |

## 아키텍처

```mermaid
flowchart TD
    CLI[CLI / 스케줄러 / 채팅] --> Runner[Workflow Runner]
    Runner --> Registry[Connector Registry]
    Registry --> Gmail[Gmail Connector]
    Registry --> Naver[Naver Mail Connector]
    Registry --> Docs[Documents Connector]
    Registry --> Meeting[Meeting Connector]
    Registry --> WebAPI[Generic REST API Connector]
    Registry --> Zapier[Zapier Webhook Bridge]
    Gmail --> GoogleAPI[Google API]
    Naver --> IMAP[네이버 IMAP/SMTP]
    Docs --> Office[Excel / PowerPoint / Word 파일]
    WebAPI --> AnyAPI[임의의 REST API]
    Zapier --> Apps[Zapier에 연결된 수천 개 앱]
    Config[.env / 시크릿 매니저] -. 자격증명 주입 .-> Registry
```

## 빠른 시작

```bash
git clone <your-repo-url>
cd work-automation-agent
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # 필요한 서비스의 키만 채우세요
PYTHONPATH=src python -m agent --help
PYTHONPATH=src python -m agent connectors
PYTHONPATH=src python -m agent workflow list
PYTHONPATH=src python -m agent workflow run meeting_to_doc --demo
PYTHONPATH=src python -m agent workflow run excel_to_ppt --demo
```

패키지로 설치하면 `work-agent` 명령도 사용할 수 있습니다.

```bash
pip install -e .
work-agent connectors
```

## 연동 목록과 상태

| 연동 | 방식 | 필요한 설정 | 상태 |
|---|---|---|---|
| Gmail | Google API (OAuth) | `GOOGLE_CREDENTIALS_PATH`, `GOOGLE_TOKEN_PATH` | 구현됨, 자격증명 필요 |
| 네이버메일 | IMAP/SMTP + 앱 비밀번호 | `NAVER_EMAIL`, `NAVER_APP_PASSWORD` | 구현됨, 자격증명 필요 |
| Claude (문서 생성) | Anthropic API | `ant auth login` 또는 `ANTHROPIC_API_KEY` | 구현됨 (`--offline`은 키 불필요) |
| 엑셀 MCP | excel-mcp-server (stdio) | `pip install excel-mcp-server` | 구현됨, 기본 자동 사용 |
| Excel | openpyxl | 없음 | 바로 사용 가능 |
| PowerPoint | python-pptx | 없음 | 바로 사용 가능 |
| Word | python-docx | 없음 | 바로 사용 가능 |
| 회의록 | 텍스트 구조화 + Word 변환 | 없음 | 바로 사용 가능 |
| 범용 REST API | requests | `WEB_API_BASE_URL`, `WEB_API_TOKEN` | 구현됨 |
| Zapier | 웹훅 POST | `ZAPIER_WEBHOOK_URL` | 구현됨, 웹훅 URL 필요 |

자격증명이 없으면 커넥터는 조용히 실패하지 않고, 어떤 환경변수를 어디에 넣어야 하는지 안내하는 `ConfigurationError`를 발생시킵니다.

## 예시 워크플로

- `workflows/morning_briefing.py` — Gmail/네이버메일 최근 메일을 모아 아침 브리핑 텍스트 생성
- `workflows/meeting_to_doc.py` — 회의 메모를 회의록 Word 문서로 만들고 선택적으로 메일 발송
- `workflows/excel_to_ppt.py` — 엑셀 표 데이터를 파워포인트 보고서로 변환

## 보안 원칙

- 실제 토큰·비밀번호·앱 비밀번호는 코드와 Git에 절대 넣지 않습니다.
- 자격증명은 `.env`(로컬) 또는 시크릿 매니저에서만 읽습니다. `.env`는 `.gitignore`에 포함되어 있습니다.
- 메일 발송, 외부 API 쓰기 같은 외부 효과는 워크플로에서 명시적으로 호출할 때만 일어납니다.

자세한 설계는 [docs/architecture.md](docs/architecture.md), 새 앱 추가 방법은 [docs/connectors.md](docs/connectors.md)를 참고하세요.

## 로드맵

- [ ] Google Calendar / Drive / Sheets 커넥터
- [ ] Slack / 카카오워크 / 텔레그램 알림 커넥터
- [ ] 노션 / Confluence 문서 동기화
- [ ] 스케줄러(cron) 및 웹훅 수신 서버
- [ ] 승인 단계(사람 확인 후 발송)를 워크플로에 내장
- [ ] 실행 이력 저장소(SQLite)와 재시도 정책 고도화

## 라이선스

MIT
