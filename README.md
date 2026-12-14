# Work Automation Agent

Relay처럼 앱·웹사이트·API를 연결해 반복 업무를 자동화하는 Python 기반 업무 자동화 에이전트 스타터 프로젝트입니다.

엑셀·파워포인트·워드 문서, 회의록, Gmail, 네이버메일, 임의 REST API, Zapier 웹훅을 하나의 커넥터 인터페이스로 다룹니다. 새 앱은 커넥터 클래스 하나를 추가하는 방식으로 확장합니다.

## 주요 기능

| 영역 | 기능 |
|---|---|
| 문서 | Excel 읽기·쓰기·표 생성, PowerPoint 슬라이드·표 생성, Word 보고서 생성 |
| 회의록 | 회의 메모/녹취 텍스트를 결정사항·할 일·담당자·기한 구조로 정리하고 Word로 변환 |
| Gmail | Gmail API 검색·읽기·초안 작성·발송 |
| 네이버메일 | IMAP/SMTP 기반 읽기·검색·발송 (앱 비밀번호 사용) |
| 범용 API | 인증 헤더·재시도·타임아웃을 갖춘 REST API 커넥터 |
| Zapier | 전용 연동이 없는 앱을 웹훅으로 연결 |
| 워크플로 | 단계 정의·순차 실행·결과 기록을 지원하는 실행기 |
| CLI | 커넥터 목록 조회, 워크플로 실행 |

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
