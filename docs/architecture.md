# 아키텍처

## 설계 원칙

1. **커넥터 우선** — 모든 외부 앱·웹사이트·API는 `BaseConnector`를 구현한 커넥터로 감쌉니다. 워크플로는 특정 서비스의 SDK를 직접 알지 못합니다.
2. **자격증명 분리** — 비밀값은 코드에 하드코딩하지 않습니다. `.env`(로컬) 또는 시크릿 매니저에서 환경변수로만 주입합니다.
3. **명확한 실패** — 자격증명이 없으면 커넥터는 어떤 환경변수가 필요한지 안내하는 `ConfigurationError`를 발생시킵니다. 조용한 실패는 없습니다.
4. **외부 효과의 명시성** — 메일 발송, API 쓰기 같은 외부 효과는 워크플로 단계에서 명시적으로 호출할 때만 일어납니다. 읽기 전용 액션과 쓰기 액션을 구분합니다.
5. **작은 단위, 조합 가능** — 워크플로는 이름 있는 단계(step)의 순서일 뿐입니다. 단계는 공유 컨텍스트(dict)를 읽고 씁니다.

## 구성 요소

```text
src/agent/
  core/
    config.py       환경변수(.env) 로딩, Settings
    observability.py 로깅 설정
    connector.py    BaseConnector, Action, ConfigurationError
    registry.py     내장 커넥터 레지스트리
    workflow.py     Workflow, Step, WorkflowRunner, 실행 결과 기록
  connectors/
    gmail.py        Gmail API
    naver_mail.py   네이버메일 IMAP/SMTP
    documents.py    Excel / PowerPoint / Word
    meeting.py      회의록 구조화
    web_api.py      범용 REST API
    zapier.py       Zapier 웹훅 브리지
  cli.py            명령줄 진입점
workflows/
  morning_briefing.py
  meeting_to_doc.py
  excel_to_ppt.py
```

## 실행 흐름

```mermaid
sequenceDiagram
    participant User as 사용자/스케줄러
    participant CLI
    participant Runner as WorkflowRunner
    participant Conn as Connector
    participant Ext as 외부 서비스
    User->>CLI: workflow run meeting_to_doc
    CLI->>Runner: Workflow 실행
    Runner->>Conn: 액션 호출 (컨텍스트 전달)
    Conn->>Ext: API/파일 작업
    Ext-->>Conn: 결과
    Conn-->>Runner: 결과 기록
    Runner-->>User: 단계별 성공/실패 리포트
```

## 워크플로 실행기

- `Step(name, func)` — `func(context) -> Any` 형태의 단계
- `Workflow(name, steps, stop_on_error=True)` — 단계 묶음
- `WorkflowRunner.run(workflow, initial_context)` — 단계별 `StepResult`(성공 여부, 소요 시간, 오류, 반환값)를 기록하고 `WorkflowResult`를 반환
- 단계 간 데이터는 공유 `context` dict로 전달합니다. 예: 회의록 단계가 `context["minutes_path"]`를 채우면 발송 단계가 그 경로를 읽습니다.

## 보안

- `.env`, `credentials.json`, `token.json`은 `.gitignore`에 포함되어 Git에 올라가지 않습니다.
- 운영 환경에서는 AWS Secrets Manager, GCP Secret Manager, 1Password 같은 시크릿 매니저에서 환경변수로 주입하세요.
- 네이버메일은 계정 비밀번호가 아닌 **앱 비밀번호**를 사용합니다.
- Gmail은 OAuth 토큰 파일을 로컬에 보관합니다. 토큰 파일 권한을 제한하세요(`chmod 600 token.json`).
- 로그에는 메일 본문, 토큰, 비밀번호를 남기지 않습니다.

## 확장 방향

- 스케줄러: cron 또는 APScheduler로 워크플로를 주기 실행
- 웹훅 수신: FastAPI 서버를 얹어 외부 이벤트로 워크플로 트리거
- 승인 단계: 발송 전 사람 확인을 워크플로 단계로 내장
- 실행 이력: SQLite에 `WorkflowResult`를 저장해 감사/재실행 지원
