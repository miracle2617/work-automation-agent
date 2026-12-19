# 문서 만들기

한 줄 요청을 적으면 Claude가 자료를 찾아 내용을 쓰고, 바로 열리는 **PPT(.pptx) · 워드(.docx) · 엑셀(.xlsx)** 파일로 만들어 주는 웹 화면입니다.
설치, 서버, API 키가 필요 없습니다. claude.ai에 올린 페이지를 열면 바로 씁니다.

## 어떻게 동작하나

1. **조사**: "웹에서 찾아 쓰기"를 켜면 Claude가 웹 검색으로 사실·숫자·출처를 모읍니다.
2. **작성**: Claude가 파일 종류마다 정해진 JSON 형식으로 내용을 씁니다(슬라이드, 장, 셀과 수식).
3. **점검**: 프로그램이 빈칸(`__`, TBD), 요청한 장수, 요청한 엑셀 함수, 모든 수식의 계산 오류, 피벗 필드, 차트 값 개수를 검사합니다.
4. **보완**: 문제가 있으면 목록을 Claude에게 돌려주고 한 번 고치게 합니다. 고친 결과가 더 나을 때만 바꿉니다.
5. **파일**: `app/js`의 생성기가 실제 Office 파일을 만듭니다. 차트는 PowerPoint·Word 안에서 데이터 편집이 되는 네이티브 차트이고, 엑셀은 수식·표·피벗·조건부 서식·데이터 유효성이 살아 있습니다.

PPT는 [epoko77-ai/design-diversity](https://github.com/epoko77-ai/design-diversity)(MIT)의 60가지 디자인 팩 중에서 고릅니다.

## 폴더

| 경로 | 내용 |
|---|---|
| `app/index.html`, `app/app.js`, `app/app.css` | 화면 |
| `app/js/engine.js` | 조사 → 작성 → 점검 → 보완 흐름과 Claude에게 주는 지시문 |
| `app/js/pptx.js`, `docx.js`, `xlsx*.js`, `chartkit.js` | Office 파일 생성기 |
| `app/js/formula.js` | 엑셀 수식 계산기(수식 오류를 미리 찾는 데 씀) |
| `app/js/design-packs.js`, `design.js` | 60가지 PPT 디자인 |
| `tests/` | 테스트와 기준 스펙(`tests/specs`) |

## 테스트

```bash
npm test          # Node 18 이상. 엔진 흐름(가짜 Claude), 파일 생성, 60개 디자인, ISO/IEC 29500 스키마 검사
node tests/render.js out tests/specs/*.json   # 기준 스펙을 실제 파일로 만들어 보기
```

스키마 검사에는 `python3`와 `lxml`이 필요합니다(없으면 그 테스트만 건너뜁니다).
