# Tekla 철골 3D 자동 설계 에이전트

자연어 요구사항 한 줄을 넣으면 **구조설계 → 접합부까지 상세화된 철골 3D 모델 → Tekla Structures 반영 파일**을 자동으로 만듭니다.

```bash
PYTHONPATH=src python -m agent tekla "3층 철골 사무실, X방향 8m 4경간, Y방향 7m 3경간, 1층 층고 4.5m, 기준층 4m, 역V형 가새"
PYTHONPATH=src python -m agent tekla "폭 24m 길이 60m 철골 창고, 처마높이 9m, 지붕경사 1/10, 프레임 간격 7.5m" --out output/wh24
PYTHONPATH=src python -m agent tekla --dry-run "5층 철골 모멘트골조 사무실 X방향 7m 5경간 Y방향 8m 3경간 층고 4m"
PYTHONPATH=src python -m agent tekla --llm "물류센터인데 지게차가 다니니까 기둥 간격 넓게, 폭 48m 길이 96m 정도"
```

## 파이프라인

```mermaid
flowchart LR
    P[자연어 프롬프트] --> I[해석<br/>규칙 파서 / Claude]
    I --> S[BuildingSpec]
    S --> D[구조설계<br/>하중·지진·골조해석·LRFD]
    D --> B[3D 상세 모델<br/>부재·플레이트·볼트·용접]
    B --> Q[품질검사<br/>간섭·볼트 관통·연단거리]
    Q --> E1[Tekla 매크로 C#]
    Q --> E2[IFC4]
    Q --> E3[3D 뷰어 HTML]
    Q --> E4[물량 Excel]
    Q --> E5[설계보고서 MD/DOCX]
```

| 단계 | 모듈 | 내용 |
|---|---|---|
| 해석 | `agent/tekla/nl_parser.py`, `llm_parser.py` | 한국어·영어 치수/경간/층고/가새/강종/주각/볼트 해석. 빠진 값은 용도별 기본값으로 채우고 `가정`으로 기록. `--llm`이면 Claude 구조화 출력으로 자유 서술 해석(실패 시 규칙 파서로 자동 전환) |
| 설계 | `agent/tekla/design.py`, `frame2d.py` | KDS 41 하중, 등가정적 지진하중, 2D 직접강성법 골조해석, KDS 41 31 / AISC 360 LRFD 부재 검토(휨·전단·좌굴·상호작용·처짐), 접합부 설계(전단탭, 엔드플레이트, 주각, 가새 단부, 기둥 이음) |
| 모델 | `agent/tekla/builder/` | 다층 가새/모멘트골조, 단층 박공 라멘(헌치, 다경간 중간기둥). 부재 피팅·따내기, 플레이트, 볼트 그룹, 공장/현장 용접, 어셈블리·마크 번호 |
| 검사 | `agent/tekla/clash.py` | 볼록 프리즘 SAT 간섭 검사, 볼트가 모든 판을 관통하는지·연단거리 ≥ 1.2d 검사 |
| 출력 | `agent/tekla/export/` | Tekla 매크로, 콘솔 프로젝트, IFC4, 3D 뷰어, Excel, 보고서, spec.json |

## 지원 구조와 상세

**다층 철골 골조** (사무소·학교·병원·상가·주차장·공장 등)

- 기둥: 층 묶음별 단면, 이음 위치(바닥 +1 m)에 플랜지·웨브 이음판과 필러, 캡플레이트
- 주각: 베이스플레이트, 앵커볼트(너트 2개·와셔판), 고정주각 리브. 가새 거셋이 있는 면은 거셋이 리브 역할
- 보: 큰보·작은보(그리드보), 전단 플레이트 접합(웨브 접합 시 연장 탭), 작은보 상·하부 따내기
- 모멘트골조: 확장 엔드플레이트 강접 + 기둥 스티프너
- 가새: 역V형 / X형 / 단일 가새, 거셋판 + 양면 이음판 + 필러, 역V형 보 웨브 스티프너. 가새 축력이 크면 가새 구면 칸 수를 자동으로 늘림

**단층 박공 라멘** (창고·공장·물류창고)

- 기둥·라프터, 헌치(웨브·플랜지), 무릎·용마루 엔드플레이트 모멘트접합, 라프터 이음(중도리 사이, 중간기둥 회피)
- 다경간 단일 박공(중간기둥, 두부 핀 캡플레이트), 대스팬용 용접 BH 단면
- 중도리·띠장(거트), 처마 스트럿, 벽·지붕 환봉 가새(턴버클, 탭 볼트 수는 환봉 인장강도로 산정)
- 박공벽 샛기둥, 박공 띠장(팩 플레이트, 모서리 받침판)

## 산출물

| 파일 | 설명 |
|---|---|
| `tekla_macro.cs` | Tekla 모델링 매크로. 모델 폴더(또는 `XS_MACRO_DIRECTORY`)의 `modeling` 폴더에 복사 → 응용 프로그램 및 컴포넌트 > 매크로에서 실행 |
| `tekla_console/` | 같은 빌더의 .NET Framework 4.8 콘솔 프로젝트(`Tekla.Structures.Model` NuGet). Tekla가 모델을 연 상태에서 `dotnet build` 후 실행 |
| `model.ifc` | IFC4: 부재·플레이트 실형상, 어셈블리(IfcElementAssembly), 볼트(IfcMechanicalFastener, 볼트·와셔·너트 형상), 용접(IfcFastener), 재질·속성 |
| `viewer.html` | 브라우저 3D 뷰어: 레이어, 부재 선택 정보, 어셈블리 선택, 높이 단면, 검토표 |
| `bom.xlsx` | 요약 · 부재목록 · 어셈블리 · 볼트 · 용접 · 접합부 · 구조검토 · 입력해석 |
| `design_report.md/.docx` | 설계 조건, 하중, 단면, 부재 검토, 접합부, 물량, 품질검사, Tekla 반영 방법 |
| `spec.json` | 해석된 설계 조건과 통계(재현용) |

### Tekla 매크로가 만드는 것

- 그리드(라벨·레벨 포함), 형강 부재(`Beam`), 플레이트(`ContourPlate`), 피팅(`Fitting`), 따내기(`BooleanPart`)
- 볼트 그룹(`BoltArray`): 고장력볼트, 앵커 구멍(볼트 없음), 장공. 볼트 규격·길이는 Tekla가 체결 두께로 계산
- 용접(`Weld`): 공장/현장 구분, 필릿·완전용입. Tekla가 공장 용접으로 어셈블리를 구성
- 부재/어셈블리 접두어, 클래스, 이름, UDA(`USER_FIELD_1` 부재마크, `USER_FIELD_2` 어셈블리마크, `comment` 접합 상세)
- 프로파일·재질·볼트 규격은 열린 모델의 카탈로그에서 후보 이름(예: `H400*200*8*13`, `H-400X200X8X13`)을 찾아 쓰고, 없으면 파라메트릭(`HI400-8-13*200`)으로 대체
- 단면 방향은 실행 시 시험 부재로 실측 보정하므로 환경 설정과 무관하게 같은 방향으로 생성

실행 후 **번호 매기기**를 수행하면 마크가 확정됩니다. 마크 규칙(형상이 같으면 같은 마크)은 보고서·Excel과 같습니다.

## Python API

```python
from agent.tekla import TeklaDesignAgent

run = TeklaDesignAgent().run("4층 철골 병원, X방향 7.2m 5경간, Y방향 8.4m 3경간, 층고 4m, X형 가새, SM355, 고정주각",
                             out_dir="output/hospital")
print(run.summary_ko())
print(run.stats())          # 강재량, 부재/플레이트/볼트/용접 수, 최대 D/C, 간섭, 볼트 이상
print(run.files["macro"])   # tekla_macro.cs 경로
```

커넥터와 워크플로로도 쓸 수 있습니다.

```python
from agent.core.registry import builtin_registry
tekla = builtin_registry().get("tekla")
result = tekla.run_action("design_model", prompt="폭 30m 길이 72m 공장, 처마 10m, 경사 5%")
```

```bash
PYTHONPATH=src python -m agent workflow run tekla_design --demo
```

## Claude로 자유 서술 해석 (`--llm`)

정형화되지 않은 요구("지게차 동선 때문에 기둥 간격 넓게…")는 Claude가 설계 조건 JSON으로 바꿉니다. 결과는 규칙 파서와 같은 `BuildingSpec`이며, Claude가 비워 둔 항목은 규칙 파서 값으로 채웁니다.

```bash
pip install anthropic
ant auth login            # 또는 .env에 ANTHROPIC_API_KEY 설정
PYTHONPATH=src python -m agent tekla --llm "..."
```

모델은 기본 `claude-opus-5-5`이며 `--model` 또는 `TEKLA_AGENT_MODEL`로 바꿀 수 있습니다. 자격증명이 없거나 호출이 실패하면 경고를 남기고 규칙 기반 파서로 계속 진행합니다.

## 품질 보증

- 모든 생성 모델은 간섭 0건·볼트 이상 0건을 목표로 검사하며, 결과가 보고서·Excel·뷰어에 표시됩니다.
- `tests/test_tekla.py`: 파서, 대표 7개 모델의 간섭/볼트/설계비, 전체 내보내기, IFC 스키마 검증(ifcopenshell 설치 시), 매크로 컴파일·실행(mono 설치 시, Tekla API 스텁 사용)

## 한계

- 기본설계 수준 자동화입니다. 실제 제작·시공 전에는 구조기술사 검토가 필요합니다(기초, 진동, 2차 부재 상세 등).
- 크레인, 지하층, 계단, 외장재, 콘크리트 부재는 모델링하지 않으며 요청에 포함되면 메모로 남깁니다.
- 라프터 플라이브레이스(앵글)는 설계 가정에만 반영되어 있습니다.
