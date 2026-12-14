# 커넥터 가이드

## 커넥터 인터페이스

모든 커넥터는 `agent.core.connector.BaseConnector`를 상속합니다.

```python
from agent.core.connector import BaseConnector, ConfigurationError

class SlackConnector(BaseConnector):
    name = "slack"
    description = "Slack 메시지 발송"

    def __init__(self, settings):
        super().__init__(settings)
        self._register("send_message", self.send_message, "채널에 메시지 발송")

    def check_connection(self):
        token = self.settings.get("SLACK_BOT_TOKEN")
        if not token:
            raise ConfigurationError(
                "SLACK_BOT_TOKEN이 설정되지 않았습니다. .env에 SLACK_BOT_TOKEN=... 를 추가하세요."
            )
        return {"ok": True, "connector": self.name}

    def send_message(self, channel, text):
        self.check_connection()
        ...
```

필수 요소:

| 요소 | 설명 |
|---|---|
| `name` | 레지스트리와 CLI에서 쓰는 고유 이름 (예: `gmail`) |
| `description` | 한 줄 설명 |
| `check_connection()` | 자격증명·연결 상태 확인. 없으면 `ConfigurationError`로 설정 방법 안내 |
| 액션 등록 | `self._register("액션명", 메서드, "설명")`으로 액션 레지스트리에 등록 |
| `run_action(name, **kwargs)` | 베이스 클래스가 제공하는 공통 실행 진입점 |

## 새 앱 추가 방법

1. `src/agent/connectors/<앱이름>.py` 파일을 만듭니다.
2. `BaseConnector`를 상속하고 `name`, `description`, `check_connection()`을 구현합니다.
3. 필요한 액션을 메서드로 만들고 `_register()`로 등록합니다.
4. 자격증명은 `self.settings.get("환경변수명")`으로만 읽습니다. 코드에 비밀값을 적지 않습니다.
5. `.env.example`에 키 이름만 추가합니다(실제 값 금지).
6. `src/agent/core/registry.py`의 `builtin_connectors()`에 인스턴스를 추가합니다.
7. `tests/`에 스모크 테스트를 추가합니다. 자격증명이 필요한 액션은 설정 누락 시 에러가 나는지 테스트하세요.

전용 API가 없는 앱은 두 가지 우회로가 있습니다.

- **Zapier 브리지** (`connectors/zapier.py`): Zapier에 연결된 앱이면 웹훅 하나로 트리거할 수 있습니다.
- **범용 REST API** (`connectors/web_api.py`): REST API가 있는 서비스는 베이스 URL과 토큰만으로 바로 호출합니다.

## 내장 커넥터

### Gmail (`gmail`)

- 방식: Gmail API + OAuth 2.0
- 설정: Google Cloud Console에서 Gmail API를 활성화하고 OAuth 클라이언트 JSON을 받아 `GOOGLE_CREDENTIALS_PATH`에 경로를 지정합니다. 첫 실행 시 브라우저 인증 후 `GOOGLE_TOKEN_PATH`에 토큰이 저장됩니다.
- 액션: `search_messages`, `get_message`, `create_draft`, `send_message`

### 네이버메일 (`naver_mail`)

- 방식: IMAP(읽기·검색) / SMTP(발송)
- 설정: 네이버 메일 환경설정에서 IMAP/SMTP 사용을 켜고 **앱 비밀번호**를 발급받아 `NAVER_EMAIL`, `NAVER_APP_PASSWORD`에 넣습니다.
- 액션: `search_messages`, `list_recent`, `send_message`

### 문서 (`documents`)

- 방식: 로컬 파일 (openpyxl, python-pptx, python-docx)
- 설정: 없음. 결과 파일은 `AGENT_OUTPUT_DIR`(기본 `output/`) 아래에 만듭니다.
- 액션: `create_excel`, `read_excel`, `create_powerpoint`, `create_word`

### 회의록 (`meeting`)

- 방식: 텍스트 구조화 휴리스틱 + Word 변환
- 설정: 없음
- 액션: `structure_notes`, `create_minutes_document`
- 입력 팁: 메모에 `결정:`, `할 일:`, `담당:`, `기한:` 같은 표지를 쓰면 더 정확히 구조화됩니다.

### 범용 REST API (`web_api`)

- 방식: requests, Bearer 토큰 인증, 지수 백오프 재시도, 타임아웃
- 설정: `WEB_API_BASE_URL`, `WEB_API_TOKEN`
- 액션: `request`, `get`, `post`

### Zapier (`zapier`)

- 방식: 웹훅 POST
- 설정: Zapier에서 Catch Hook 트리거를 만들고 발급된 URL을 `ZAPIER_WEBHOOK_URL`에 넣습니다.
- 액션: `trigger`
