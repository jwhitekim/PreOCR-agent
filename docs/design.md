# 공통 기술 설계 v0.6

상위 기준은 [contract.md](contract.md)이다. 이 문서는 구현 방식과 미정 사항을 관리한다. spec에는 관찰 가능한 요구사항만, 작업 상태에는 [tasks.md](tasks.md)를 사용한다.

## 0. 코드 구조

현재 폴더 구조는 [SWE-agent](https://github.com/SWE-agent/SWE-agent)의 배치를 따른다. 에이전트가 행동하는 대상은 `environment/`, 에이전트가 쓰는 도구는 `tools/`, 실행과 채점은 `run/`에 둔다.

| 경로 | 내용 |
| --- | --- |
| `preocragent/environment/` | 평가 데이터(`bmod.py`)와 고정 OCR 엔진(`engines.py`) |
| `preocragent/tools/` | 필터 도구 모음과 계획 실행기(`filters.py`) |
| `preocragent/agent/` | 판단 신호(`signals.py`), VLM 백엔드(`models.py`, 현재 사용처 없음). 자체 루프 `agent.py`는 삭제했다(tasks 124) |
| `preocragent/baselines/` | 비교군: 무처리·고정 계획(`base.py`), 고정 파이프라인(`fixed.py`), Bui 등(`bui.py`), DocRes(`docres.py`), Oracle(`oracle.py`) |
| `preocragent/run/` | CLI(`evaluate.py`: prepare/run/score), 보정(`calibrate.py`), 비교군 보정·실행(`run_baseline.py`), 지표(`metrics.py`) |
| `config/` | 에이전트 설정(`agent/default.yaml`·`image_only.yaml`·`no_reflection.yaml`, 모두 삭제 예정), 엔진별 판단 신호 설정(`judgment/<engine>.yaml`), 비교군 설정(`baselines/<method>_<engine>.yaml`) |
| `tests/` | 단위 테스트 |
| `trajectories/` | 실행 산출물. git에서 제외한다 |

현재 진입점은 `python -m preocragent <prepare|run|score|calibrate|agent|baseline|experiment>`이다. `agent` 진입점은 2026-11-21 사용자 결정에 따라 자체 루프와 함께 제거 예정이다(삭제 시점은 9절). `pyproject.toml`의 패키지 탐색은 `preocragent*`만 포함하므로 새 코드는 `preocragent` 아래에 둔다(9절). 새 의존성과 패키지 노출은 W2가 담당한다.

목표 구조는 9절 「경로와 소유」에 확정했다(2026-11-23). 아직 만들지 않은 경로이며, 현재 디렉터리가 이 구조로 바뀌었다는 뜻은 아니다.

| 확정 경로 | 목표 역할 |
| --- | --- |
| `preocragent/aci/` | 여러 에이전트 실행 환경이 공유하는 OCR-ACI(세션·가드레일, 로컬 서버, 도구 클라이언트, 몽타주). 기존 필터·판단 신호 연결 |
| `preocragent/runners/` | OpenHands·smolagents·agent-base 실행, 과제 디렉터리 격리, 제출 수집과 공통 OCR 채점. ACI 없는 조건에는 기존 필터 모음 코드를 넣지 않음(2026-11-21 사용자 결정) |
| `config/aci/`, `config/runners/` | OCR-ACI 설정·지침 문안, 공통 과제문·프레임워크별 실행 설정 |
| agent-base 패키지(`/home/prml/workspace/agent-base`, 외부 의존성) | 제안 에이전트의 5개 모듈(지각·계획·행동·피드백·메모리) 프레임워크. 설치해 쓰며 코드를 복사하지 않음(2026-11-22 사용자 결정) |

## 1. evaluation: 데이터와 지표

### B-MOD 단위와 분할

입력은 `b-mod_lines.zip`의 높이 48px 보정 줄 이미지이다. 현재 `bmod.prepare`는 9개 목록 파일을 모두 추출하고 지정 split의 줄 이미지만 추출한다. 이미 존재하는 이미지는 건너뛰며 반환값은 새로 추출한 이미지 수이다. 기본 추출 split은 valid이다.

`Line.photo_id`는 파일명의 `.jpg_rec_` 앞부분이다. `group_by_photo`는 이를 기준으로 줄을 묶는다. `select_photos`는 사진 ID를 정렬하고 seed로 섞어 사진 단위로 선택하므로, split 전체(모든 난이도)에서 한 사진의 줄이 표본 추출 때문에 일부만 잘리지 않는다. `--max-photos` 기본값은 제한 없음, seed 기본값은 0이다.

B-MOD valid는 테스트 전용이다. 원 논문의 페이지 템플릿 단위 8:1:1 분할을 유지한다. 합성 세트는 만들지 않으므로(2026-11-21 사용자 결정) 검증은 B-MOD train 일부에서 한다(3·5절). 정답 사용과 분리 원칙은 [contract.md C4](contract.md#c4-정답-사용과-데이터-분리)를 인용한다.

### 합성 열화 세트

arXiv PDF에서 본문 줄 텍스트와 좌표를 추출하고, 렌더링 페이지에 Augraphy를 적용한다. 수식·표·캡션을 제외하며, 추출한 줄 좌표로 OCR 결과를 정답 줄에 대응시킨다. 논문 또는 페이지 원본 단위로 검증·테스트를 분리하고 같은 원본의 열화 변형도 함께 배정한다. 이번 범위에서 제외한다(2026-11-21 사용자 결정). 생성·로딩은 구현하지 않으며, 기존 합성 세트 요구의 미충족 범위와 W5·RQ1의 합성 세트 보고 제외는 7절에 남긴다. contract C4·C6은 유지한다.

### OCR 어댑터

현재 `OcrResult`는 텍스트와 신뢰도 목록을 제공한다. 평균 신뢰도는 목록의 산술평균이며 목록이 비면 0.0이다. 이것만으로 두 엔진의 신뢰도가 같은 의미나 보정 수준을 갖는다고 가정하지 않는다.

| 엔진 | 현재 구현 |
| --- | --- |
| EasyOCR | `Reader(['en'], gpu=True, verbose=False)`가 기본. B-MOD 줄 전체를 하나의 수평 상자로 `recognize`에 전달하며 CRAFT 검출은 건너뛴다. 컬러 입력은 BGR에서 회색조로 변환한다. 반환 인식 항목의 텍스트를 공백으로 연결하고 항목별 신뢰도를 보존한다. |
| Tesseract | 언어 `eng`, `--psm 7`이 기본. `image_to_data`에서 비어 있지 않고 신뢰도가 음수가 아닌 단어만 취하며 신뢰도를 100으로 나눈다. |

제안서의 일반적인 EasyOCR 구성 설명과 달리, 현재 줄 이미지 평가는 검출기를 사용하지 않는다. EasyOCR 신뢰도 목록은 인식 항목 단위이며 Tesseract의 단어별 목록과 단위를 혼동하지 않는다. 합성 페이지의 검출·줄 대응은 합성 세트 제외(2026-11-21 사용자 결정)에 따라 다루지 않는다.

Tesseract 실행 파일은 생성자 `cmd` → `TESSERACT_CMD` → 프로젝트 `.tools/tesseract/bin/tesseract` → PATH 순으로 찾는다. 찾지 못하면 오류를 낸다. 확인된 환경은 `.venv`의 system-site-packages, easyocr 1.7.2, pytesseract, rapidfuzz와 Tesseract 5.5.3이다. 데이터·결과·환경·바이너리는 각각 git에서 제외된 `data/`, `trajectories/`, `.venv/`, `.tools/`에 있다.

### 지표와 결측

계산 정의는 [contract.md C6](contract.md#c6-정확도-평가)를 따른다. 현재 정규화는 `" ".join(text.split())`이다. 문자는 정규화된 문자열을 그대로 비교하므로 단어 사이 공백도 문자 수에 포함한다. 단어는 공백 분할 토큰을 사용한다. rapidfuzz가 있으면 이를 사용하고, 없으면 동적 계획법 Levenshtein으로 대체한다.

난이도별과 `all`에 줄 수, 누락 예측 수, 문자·단어 오류 수와 정답 수, CER/WER을 저장한다. 입력에 등장하지 않은 난이도는 별도 키를 만들지 않는다. 분모가 0인 집계의 비율은 현재 코드에서 0.0이다. 이 경계값을 유효한 데이터의 성능 근거로 사용하지 않는다.

예측 키가 없으면 빈 문자열로 채점하고 `n_missing`을 늘린다. OCR이 실제로 빈 문자열을 반환한 줄도 삭제 오류로 채점하지만 키는 존재하므로 `n_missing`은 늘리지 않는다. 이미지 로딩 실패 줄은 실행 중 건너뛰며, 최종 집계에는 누락 예측으로 포함한다.

### 실행과 저장 경계

`run`의 기본값은 B-MOD valid, easyocr, 전처리 없음이다. `--plan "tool:level,..."`을 주면 그 계획을 모든 줄에 같은 순서로 적용한다. 이는 고정 계획이므로 3단계 제한을 두지 않는다. 정답이 없는 줄이 있으면 OCR 실행 전에 중단한다. 실행은 `predictions.txt`, `lines.jsonl`, `metrics.json`을 저장한다. 읽지 못한 이미지는 앞의 두 파일에 없지만 지표 집계에서는 삭제 오류가 된다.

`predictions.txt`는 `파일명 전사` 형식이다. `lines.jsonl`은 줄·사진 ID, 난이도, 정답·예측, 신뢰도와 문자·단어 오류 수 및 정답 수를 담는다. 이는 평가 산출물이며 에이전트 입력으로 정답을 되돌려 보내지 않는다. `metrics.json`의 meta에는 엔진, 전처리 계획과 단계별 실제 파라미터, split, max_photos, seed, 사진 수, 실행 구간 시간, OCR 호출 수가 있다. 현재 호출 수는 예측 딕셔너리의 크기로 기록한다. VLM 호출 수나 이미지별 비용은 아직 기록하지 않는다.

`score`는 기존 예측을 다시 채점한다. 기본적으로 전체 split을 채점하고 `--only-predicted`를 주면 예측 파일에 있는 줄만 선택한다. 후자는 부분 실행 점검용이며 전체 테스트 결과로 보고하지 않는다. `--json`을 주면 지표를 저장한다. run과 마찬가지로 정답이 없는 split은 채점 전에 중단한다.

## 2. filter-tools: 허용 도구와 탐색 공간

제안서 4.1절의 후보를 모두 13개 도구로 구현했다. Otsu와 적응형 이진화, 열기와 닫기는 동작이 달라 각각 별도 도구로 둔다. 히스토그램 평활화는 CLAHE 하나로 대표한다.

모든 도구는 회색조 uint8(어두운 글자, 밝은 배경)을 받아 회색조 uint8을 돌려준다. 컬러 입력은 계획 시작 시 한 번 회색조로 바꾼다. 파라미터는 단계 1(약)·2(중)·3(강)으로 고정하고, 적용 이력에 단계와 실제 값을 함께 남긴다. 계획은 실행 전에 전체를 검증하며, 에이전트 계획은 기본 최대 3단계이고 고정 기준선은 `max_steps=None`으로 실행한다.

| 도구 | 단계 1 / 2 / 3 |
| --- | --- |
| `resize` | 배율 1.5 / 2.0 / 3.0 (확대는 cubic) |
| `gaussian`, `median` | 커널 3 / 5 / 7 |
| `bilateral` | (d, σ) = (5, 50) / (9, 75) / (13, 100) |
| `unsharp` | (σ, amount) = (1.0, 0.5) / (1.0, 1.0) / (2.0, 1.5) |
| `laplacian` | 강도 0.3 / 0.6 / 1.0 |
| `clahe` | clip 1.0 / 2.0 / 4.0, 타일 8 |
| `otsu` | Otsu 임계값 × 0.9 / 1.0 / 1.1 |
| `adaptive` | (블록, C) = (41, 10) / (21, 10) / (11, 5) |
| `morph_open`, `morph_close` | 정사각 커널 2 / 3 / 4 (회색조 연산) |
| `bg_normalize` | 7×7 팽창 후 미디언 배경 커널 21 / 41 / 81로 나눔 |
| `deskew` | 투영 분산 최대 각도 탐색 범위 ±2 / ±5 / ±10°, 0.5° 간격 |

이 값은 B-MOD 48px 줄 이미지에 맞춘 1차 값이다. 조정이 필요하면 검증 분할에서만 한다. 합성 페이지는 만들지 않으므로(2026-11-21 사용자 결정) 크기 의존 값을 합성 페이지에서 다시 확인하는 절차는 두지 않는다. 회색조 열기는 밝은 점을 지워 글자를 두껍게, 닫기는 어두운 점을 지워 획을 가늘게 만든다.

범위는 [contract.md C2](contract.md#c2-연구-범위)를 따른다. 휘어짐 펴기 등 기하 보정은 제외하고 기울기 보정은 후보에 둔다. B-MOD 줄 이미지는 이미 보정된 상태라 기울기 보정의 효과가 작을 수 있으며, 이는 실험에서 확인한다.

## 3. judgment-signals: 정답 없는 선택 기준

`preocragent/agent/signals.py`는 OCR 출력만 받는다. 정답·지표·데이터 모듈을 import하지 않으며, 테스트가 이를 확인한다.

- 사전: 시스템 단어 목록 `/usr/share/dict/american-english`. 소문자로 바꾸고 `'s`를 떼어 쓴다. 파일 md5를 보정 결과에 기록한다.
- 토큰화: 영문자 연속열을 소문자로 쓴다. 숫자와 문장부호는 무시하고, 한 글자 토큰은 `a`, `i`만 남긴다.
- 줄 신호: 엔진 평균 신뢰도, 공백을 뺀 글자 수, 토큰 수, 사전 단어 수. 빈 출력은 모두 0이다.
- 사진 집계: 신뢰도는 글자 수 가중 평균, 토큰·사전 단어 수는 합산한다. 사전 비율은 합산 사전 단어 / 합산 토큰이다.
- 결합 점수: `w·신뢰도 + (1−w)·사전 비율`. 커버리지를 켜면 `min(1, 토큰 수 / 무처리 토큰 수)`를 곱해, 글자를 지워 소수의 확실한 단어만 남긴 상태가 이기지 못하게 한다. 빈 출력은 0점이다.
- 개선 판정: 새 점수 > 현재 점수 + `min_gain`.

보정(`python -m preocragent calibrate`)은 B-MOD train 일부에서 한다. 합성 세트가 아직 없어서 이번에 정했으며, train은 valid와 페이지 템플릿 단위로 분리되어 있다. valid·test split을 주면 실행을 거부한다. 사진마다 고정된 후보 계획 13개(무처리 포함)로 OCR을 돌리고, 엔진별로 다음 순서로 고른다.

1. `w ∈ {0, .25, .5, .75, 1}` × 커버리지 on/off 중, 같은 사진 안 상태 쌍에서 점수 순서와 CER 순서가 일치하는 비율(CER 차 0.5%p 미만 쌍 제외)이 가장 높은 것. 동률이면 커버리지 on, w가 0.5에 가까운 쪽.
2. `min_gain ∈ {0, .005, .01, .02}` 중, "무처리 대비 개선" 판정의 균형 정확도가 가장 높은 것.

결과는 `config/judgment/<engine>.yaml`에 저장하고 테스트에서는 고정한다. train 사진 40장(seed 0)으로 고른 설정은 다음과 같다. 수치는 보정에 쓴 데이터에서 잰 값이다.

| 엔진 | w | 커버리지 | min_gain | 쌍별 일치율 (커버리지 없을 때 최고) |
| --- | --- | --- | --- | --- |
| EasyOCR | 0.5 | on | 0 | 0.838 (0.771) |
| Tesseract | 0.75 | on | 0 | 0.837 (0.669) |

Tesseract 행은 기록으로만 남기며 실험 범위에서 제외한다(2026-11-21 사용자 결정).

경계는 [contract.md C4–C5](contract.md#c4-정답-사용과-데이터-분리)를 따른다.

## 4. ocr-aci: 범용 에이전트의 전문화

### 현재 구현과 목표 실행기

자체 루프 `preocragent/agent/agent.py`와 agent YAML은 상태·복구 로직을 OCR-ACI로 옮긴 뒤 삭제했다(2026-11-21 사용자 결정, tasks 124). `models.py`는 Gemini SDK와 OpenAI 호환 게이트웨이를 지원하며(커밋 `7a61e08`) 현재 사용처는 없다. 기존 `run_agent.py`는 삭제했고, 에이전트 실행은 `preocragent/runners/`가 맡는다.

2026-11-22 사용자 결정에 따라 제안 에이전트는 agent-base 에이전트 + OCR-ACI이다. agent-base(`/home/prml/workspace/agent-base`)는 지각·계획·행동·피드백·메모리 5개 모듈의 프레임워크이며, PreOCR-agent는 이를 의존성으로 설치해 쓰고 코드는 복사하지 않는다. 비교는 agent-base 에이전트 ± OCR-ACI와 OpenHands·smolagents 각각의 ± OCR-ACI로 하며, OpenHands·smolagents 짝 행은 같은 ACI의 일반화 확인 행이다(2026-11-22 사용자 결정). LLM은 7절에서 정한 로컬 주 모델과 게이트웨이 추가 모델 2개를 쓴다. 이전 DDI 저장소는 OpenHands 0.62.0을 고정했으나, 이번에는 W0에서 검증한 openhands-sdk 1.63.1과 smolagents 1.26.0을 쓴다(9절). 버전을 바꾸면 이미지 전달을 다시 검증한다. 주 모델은 로컬 ollama(`http://127.0.0.1:11434/v1`)로, 추가 모델 2개만 OpenAI 호환 게이트웨이로 호출하며, 기존 백엔드 지원을 새 프레임워크 연동 완료로 보지 않는다.

| 행 정의 | 실행과 제공 환경 |
| --- | --- |
| 무처리 | 에이전트 없이 줄 이미지를 고정 OCR에 입력하는 비에이전트 행 |
| 범용 에이전트(ACI 없음) | OpenHands, smolagents, agent-base 각각에 해당 사진의 줄 이미지·OpenCV·OCR 엔진 제공. OCR-ACI 코드·지침과 기존 필터 모음 코드는 포함하지 않음 |
| 범용 에이전트 + OCR-ACI | 각 프레임워크의 공통 기반에 OCR-ACI 도구 패키지·지침·필요한 전문 실행 환경만 추가. agent-base + OCR-ACI가 제안 에이전트, OpenHands·smolagents + OCR-ACI는 같은 ACI의 일반화 확인 행 |

각 프레임워크의 짝 행은 같은 LLM·프레임워크 버전, temperature 0, 같은 최대 턴, 웹 브라우징·MCP 끔, 같은 과제문을 쓴다. + OCR-ACI 행에만 도구 패키지·지침을 추가한다. 최대 턴은 20, 시간 제한은 1200 s로 세 프레임워크에 공통이다(2026-11-29 train 확인: 32k 문맥에서 ACI 없는 행이 16~20턴에 25k~32.6k 토큰). 이전 연구의 30턴은 옮기지 않았다. 과제문은 v2, 지침은 v1로 고정했다(sha256은 `trajectories/W2/phase3/prompt_versions.json`). ACI 없는 범용 에이전트에는 기존 필터 모음 코드를 제공하지 않는다(2026-11-21 사용자 결정). 원시 실행 재료와 전용 ACI의 경계는 위 행 정의로 기록한다.

OCR-ACI 도구 패키지·지침은 특정 프레임워크에 묶지 않고 OpenHands·smolagents·agent-base에서 같은 도구 동작·판단 규칙으로 쓴다. 지침 전달 방식(OpenHands microagent, smolagents 시스템 프롬프트/도구 설명)은 미정, 구현 시 확정한다. 버전(openhands-sdk 1.63.1, smolagents 1.26.0)과 시작 메시지 이미지 전달 경로는 W0에서 확정했다(9절). 격리는 9절 「격리 실행」(프레임워크 프로세스 전체를 `bwrap`으로 실행)으로 정했다. smolagents의 최대 스텝은 20이다(위 공통 한도). 코드 실행기 종류는 미정, 구현 시 확정한다. 버전을 바꾸면 이미지 전달을 다시 검증한다.

### 도구 인터페이스와 내부 상태

도구 이름과 반환 스키마는 9절 「도구 API」에 확정했다(2026-11-23). 도구는 로컬 ACI 서버를 호출하는 얇은 클라이언트이며 세 프레임워크가 같은 클라이언트를 쓴다. W0 이미지 전달 검증(2026-11-22, 9절)에서 세 프레임워크 모두 시작 메시지 첨부 경로로 줄 몽타주가 실제 모델 요청에 들어가는 것을 확인했다. 로컬 모델의 OpenHands는 비전 설정 override가 필요하다. 도구 결과 이미지 경로는 smolagents에서 전달되지 않아 쓰지 않는다. 이전 DDI 실행은 텍스트 도구 결과를 다뤘으므로 비전 전달 근거로 삼지 않는다.

첫 검증은 완성된 ACI 없이 각 프레임워크의 최소 이미지 전달 경로로 train 줄 몽타주를 생성·관찰하고 실제 전송 요청의 이미지 항목과 모델 응답을 대조하는 것이다. 사용자 선택 모델마다 해당 호출 경로(로컬 주 모델 후보는 ollama, 추가 모델은 게이트웨이)로 같은 전달 경로를 확인하고 버전·설정·사진 ID·성공/실패 근거를 남긴다. 이미지 미전달이나 비전 미지원이면 W1·W2의 의존 구현을 보류하고 사진 보기 전달 방식을 재설계·재검증한다. 모델 대체는 사용자 결정 없이 하지 않는다.

| 도구(9절 이름) | 입력·반환 동작 |
| --- | --- |
| 사진 보기(`view_photo`) | 현재 최고 상태의 줄별 OCR 텍스트·신뢰도와 단계별 실제 값을 포함한 허용 도구 목록(JSON 텍스트, 이미지 없음). 원본 줄 몽타주(최대 6줄을 고르게 골라 세로로 이어 붙인 PNG)는 실행기가 과제 시작 메시지에 한 번 첨부한다 |
| 계획 시도(`try_plan`) | 원본에 적용할 전체 계획을 받아 검증 → 필터 적용 → 공통 OCR → 판단 점수 → 유지/복구 결과를 JSON 텍스트 피드백으로 반환(처리 후 이미지는 보내지 않음) |
| 상태·이력 조회(`get_history`) | 현재 최고 상태와 시도별 계획·점수·유지/복구 요약만 반환 |
| 제출(`submit`) | 현재 최고 상태의 전처리 결과 확정 |

문맥(대화 기록) 정책은 다음과 같다. 기본 구성은 각 프레임워크의 기본 문맥 유지 방식을 그대로 쓰고, 실제 모델 입력 토큰을 실행 기록에 남긴다. 상태·이력 조회 도구는 요약을 반환하는 도구일 뿐이며 프레임워크의 문맥 관리를 바꾸지 않는다. 문맥 관리 비교는 ablation 토론 후보로 둔다(2026-11-22 사용자 결정).

OCR-ACI는 LLM이 호출하는 위 네 도구와, 도구 안에서 자동으로 적용되는 가드레일(제어 규칙)로 나눈다. 가드레일은 도구가 아니다. LLM이 호출하거나 끌 수 없고, OCR-ACI 패키지에 들어 있으므로 짝 행의 차이에 포함된다. 논문에서는 판정과 탐색 종료를 인터페이스 안의 제어 규칙으로 두었다고 밝히고 도구로 소개하지 않는다.

| 가드레일 | 적용 위치와 동작 |
| --- | --- |
| 계획 검사 | 계획 시도: 허용 도구·수준·길이·형식 위반을 OCR 없이 거부 |
| 유지·복구 | 계획 시도: `signals.improved`가 참일 때만 현재 상태를 바꾸고, 아니면 계획·이미지·줄별 OCR 결과·신호·점수의 대응을 복구. VLM의 설명은 판정에 쓰지 않음 |
| 탐색 종료 | 계획 시도: 예산·정체·오류 한도에 도달하면 이후 계획을 OCR 없이 거부하고 최고 상태를 확정한 뒤 제출을 안내 |

기존 자체 루프의 상태 전이·rollback·탐색 종료 규칙은 이 가드레일로 옮기며, 단계 누적이 아닌 계획 단위로 비교한다. 에이전트 실행 종료(최대 턴·시간 한도)와 미제출 처리는 ACI가 아니라 실행기가 맡고 짝 행에 같게 적용한다.

[contract.md C5](contract.md#c5-판단과-복구)는 제안 시스템인 + OCR-ACI 행에 적용한다(2026-11-20 사용자 결정). ACI 없는 범용 에이전트는 대조 조건이므로 유지·복구를 스스로 판단하며, 이 차이를 짝 행에서 비교한다.

계획은 허용 도구, 파라미터 수준 1·2·3, 최대 3단계를 실행 전에 검사한다. 알 수 없는 도구·수준이나 길이 초과·형식 오류는 OCR 없이 오류 피드백을 반환한다. 이미 시도한 계획은 OCR 없이 무개선으로 센다. 계획 평가 1회는 사진의 모든 줄에 같은 계획을 적용하는 것이므로 줄 수만큼 OCR을 호출한다.

1차 값은 무처리를 포함한 계획 평가 예산 6회, 연속 무개선 2회, 형식 오류 2회 허용(초과 시 종료), 몽타주 표시 줄 최대 6개이다. 전처리·OCR·판단 점수·제출·채점은 사진의 모든 대상 줄을 사용한다(2026-11-22 사용자 결정). 예산 도달·개선 정체·허용 오류 횟수 초과 또는 제출 중 먼저 발생한 조건에서 탐색을 끝내고 최고 판단 점수 상태를 확정한다. 동점은 먼저 도달한 상태를 유지한다. 이 값과 지침·프롬프트 조정은 train 검증 분할에서만 한다. 정상 종료의 최고 상태 확정과 실행기의 제출 수락은 구분한다. 탐색이 끝나도 에이전트가 제출하지 않으면 아래 규칙대로 미제출로 처리한다.

### 제출·채점과 정답 격리

에이전트는 인식 텍스트 대신 전처리 결과(계획 또는 줄별 전처리 이미지)를 제출한다. 실행기는 모든 조건의 결과를 같은 OCR 엔진 인스턴스로 인식·채점한다([contract.md C3](contract.md#c3-공정한-비교)). ACI 없는 범용 에이전트가 VLM으로 글자를 직접 읽어 전사한 값을 예측으로 쓰는 경로를 막고, 전처리만 비교한다([contract.md C2](contract.md#c2-연구-범위)). 제출 형식·유효성 검사·종료 상태는 9절 「제출과 종료 상태」에 확정했다(2026-11-23).

모든 범용 에이전트 실행 환경의 평가 데이터는 해당 사진의 줄 이미지만 둔다. 전사가 든 B-MOD 목록, 정답 파일, 다른 사진, 보정 결과와 trajectories는 마운트하거나 이미지에 넣지 않는다. 실행기에서 확정한 추론용 신호 설정만 전달하고, 정답이 포함된 보정 산출물과 분리한다. 이전 DDI 논문의 q01 라벨 조회 기록을 근거로 프롬프트 금지에 그치지 않고 파일 접근을 격리한다. 정답 사용 경계는 [contract.md C4](contract.md#c4-정답-사용과-데이터-분리)를 인용한다.

제출이 없거나 시간·턴 한도를 넘으면 해당 줄의 예측을 누락으로 두고 [contract.md C6](contract.md#c6-정확도-평가)에 따라 삭제 오류로 채점한다. 내부 최고 상태가 있어도 미제출을 성공으로 처리하지 않는다. 제출 완료율은 별도로 보고한다.

사진 1장 = 에이전트 과제 1개이며, B-MOD는 같은 `photo_id`의 모든 대상 줄에 같은 전처리를 적용한다. 원본 페이지 사진을 입력으로 가정하지 않는다. 사진별 모델 ID·실험 날짜·에이전트 프레임워크와 버전·조건·종료 상태, 턴·토큰·시간·OCR 및 VLM 호출 수를 남긴다. 캐시 포함 프롬프트 토큰과 시간 측정 범위의 집계 세부는 6절에서 관리한다.

## 5. baselines: 공통 OCR과 비교 범위

baselines의 직접 의존은 evaluation과 filter-tools뿐이다. 에이전트나 판단 신호의 완성을 구현 전제로 요구하지 않는다. 공통 OCR 설정은 [contract.md C3](contract.md#c3-공정한-비교)를 따른다.

비교군은 사진의 줄 이미지만 받아 전처리된 이미지를 돌려준다. 실행기(`python -m preocragent baseline run`)가 모든 방법의 출력에 같은 엔진 인스턴스로 OCR을 돌리고, 엔진 설정을 `metrics.json`의 `meta.engine_settings`에 남긴다. `run`, `agent` 실행기도 같은 항목을 기록한다. 설정 선택(`baseline fit`)은 B-MOD train 일부에서만 하며 valid·test를 주면 거부한다.

| 비교군 | 적용 방식 |
| --- | --- |
| 무처리 | 읽은 이미지를 그대로 OCR에 넣는다(`run`에 `--plan`이 없을 때와 같은 입력). |
| 고정 파이프라인 | Tesseract 문서의 크기 조정 → 이진화(Otsu·적응형) → 노이즈 제거(미디언) → 팽창/침식(회색조 열기·닫기) → 기울기 보정 5단계를 모든 줄에 같게 적용한다. 단계 순서는 고정하고 단계별 변형·수준만 좌표 하강(최대 2회 반복)으로 검증 코퍼스 CER이 가장 낮게 고른다. 시작점은 `resize:2, otsu:2, median:1, morph_open:1, deskew:1`이다. |
| Bui 등 | 후보는 무처리와 도구별 단계 2(총 14개)이다. 검증 사진마다 후보별 CER을 구해 가장 낮은 후보를 라벨로 삼고(동률은 목록 앞쪽), 작은 CNN(합성곱 4블록, 입력 32×384 회색조)을 줄 단위로 학습한다. 사진 단위로 줄별 확률을 평균해 하나를 고르며, 15 epoch, Adam 1e-3, 클래스 빈도 역가중을 쓴다. 가중치는 설정 옆 `config/baselines/bui_<engine>.pt`에 둔다. |
| DocRes | 공개 코드(github.com/ZZZHANG-jx/DocRes, MIT, 커밋 `d3e3a18`)를 `.tools/DocRes`에, 가중치 `docres.pkl`(183MB)을 저자 HF Space `qubvel-hf/documents-restoration`에서 받는다. 범위 안 작업 deshadowing·appearance·deblurring 중 검증 CER로 하나를 고른다. dewarping·end2end는 MBD 경계 모델이 필요한 기하 보정이라 제외한다. 원본 `inference.py`는 MBD를 import하므로 쓰지 않고, 같은 프롬프트·추론 절차를 배열 입력으로 다시 썼다. 원본 `utils.py`는 NumPy 1.24에서 없어진 `np.bool`을 써서 import되지 않으므로, 거기서 쓰던 `convert_state_dict`와 `stride_integral`도 같은 동작으로 옮겼다. 외부 코드에서는 모델 정의만 import한다. 페이지로 학습된 모델이라 사진의 줄들을 세로로 쌓아 한 번에 복원한 뒤 줄로 다시 자른다. 줄 사이 간격과 여백은 각 줄의 테두리 색으로 채운다(흰색으로 채우면 배경 추정이 틀어져 appearance 결과가 어두워졌다). 가중치는 `weights_only=True`로 읽는다. |
| AgenticIR | Zhu et al., ICLR 2025의 논문 설명에 따라 직접 재구현한다(2026-11-22 사용자 결정). 공개 코드([Kaiwen-Zhu/AgenticIR](https://github.com/Kaiwen-Zhu/AgenticIR))는 라이선스 표기가 없어 사용하지 않는다. 출력 이미지는 공통 OCR로 채점하며, 논문·표에는 '재구현(re-implementation)'으로 표기한다. 추론에서 테스트 정답을 격리하고 재구현 코드 커밋·LLM/VLM 버전·도구 가중치·설정을 기록한다. 입력은 DocRes처럼 사진의 줄을 쌓아 사진당 1회 실행한다(train 3장 점검, 2026-11-26). 도구는 Tab. 9의 33개 중 SwinIR·Restormer·밝기 보정 12개이며(도구 공간 차이), 스케줄 응답은 JSON 스키마로 제약한다(논문 미기재, 구현 선택). VLM·LLM은 사용자 결정 전까지 로컬 qwen3.8:27b 점검용 대체(`stand_in: true`)이고, 원 논문 모델을 쓸 수 없을 때의 대체는 사용자 결정 필요이다. |
| Oracle | 탐색 범위는 무처리와 모든 도구·단계의 단일 적용(40개)이다. 정답으로 사진별 CER이 가장 낮은 후보를 고르고 동률은 목록 앞쪽을 택한다. `uses_ground_truth: true`로 표시하며, 테스트 일부(`--max-photos`)에서 그 범위 안의 상한으로만 보고한다. |

AgenticIR은 사진별 선택·반성·rollback을 DepictQA의 VLM 화질 평가로 판단한다. OCR 기준 판단의 필요성을 비교하지만 딥러닝 복원 도구 공간도 다르므로 판단 신호만의 효과로 단정하지 않는다. 직접 재구현한 비교군이므로 원 구현과의 차이도 결과 해석에 함께 밝힌다.

현재 `config/baselines/`에는 EasyOCR용 Bui YAML·가중치가 있고 Tesseract용 `bui_tesseract.yaml`·`.pt`는 없다. fixed·docres YAML은 두 엔진 모두 있다. Bui 완료 범위는 EasyOCR이다. Tesseract는 실험 범위에서 제외했으므로(2026-11-21 사용자 결정) Tesseract용 학습·설정 저장은 실험에 필요하지 않다.

`tests/test_baselines.py`의 DocRes 검사는 AST로 적용 작업과 안전한 로딩 표현을 확인하며 실제 추론을 실행하지 않는다. `.tools/DocRes/models/restormer_arch.py`와 `.tools/DocRes/checkpoints/docres.pkl`은 로컬에 있으나, 이를 테스트 추론의 통과로 보지 않는다. 보정 기록과 별도로 train에서 실제 복원→공통 OCR→산출물 저장을 점검한다.

2026-10-30 기준 보정 결과(B-MOD train, seed 0, 보정에 쓴 데이터에서 잰 CER). Tesseract 열은 기록으로만 남기며 실험 범위에서 제외한다.

| 비교군 | EasyOCR | Tesseract |
| --- | --- | --- |
| 고정 파이프라인 (20장) | `resize:1,adaptive:1,median:1,morph_open:1,deskew:1`, CER 45.5% (무처리 35.9%) | `resize:2,otsu:2,median:1,morph_close:1,deskew:2`, CER 47.0% (무처리 43.0%) |
| Bui 등 (120장) | 학습 데이터 사진 단위 정확도 0.683 | 미실행(CPU에서 수 시간 소요) |
| DocRes (20장) | deblurring, CER 25.5% (무처리 35.9%) | deblurring, CER 37.5% (무처리 43.0%) |

Oracle 정답과 결과는 일반 추론의 계획·선택에 공급하지 않는다. 학습 기반 비교군이 사용하는 코드나 모델의 범위가 이번 연구 범위와 맞는지는 적용 전에 확인한다.

## 6. experiments: 질문별 분석과 비용

RQ1·RQ2는 [contract.md C1](contract.md#c1-연구-질문)을 따른다. 주 비교표는 여러 방법의 CER/WER을 나란히 보고하며, Oracle은 표 밖에서 탐색 범위 안의 상한으로 별도 보고한다. 추가 ACI 질문은 [experiments spec](specs/experiments/spec.md)에서 관리한다.

| 비교 | 분석 대상 |
| --- | --- |
| 주 비교표(비에이전트·AgenticIR·범용 에이전트 ± OCR-ACI) | 무처리 대비 각 방법의 CER/WER, 제출 완료율·효율. AgenticIR과 agent-base + OCR-ACI는 화질 기준과 OCR 기준 판단을 비교하되 도구 공간 차이를 함께 해석 |
| OpenHands·smolagents 짝 비교 | OpenHands와 smolagents 각각에서 같은 LLM·공통 설정으로 ACI 유무를 비교해 같은 ACI의 일반화를 확인 |
| 여러 LLM | agent-base 에이전트 ± OCR-ACI 짝 행만 모델별 반복(2026-11-22 사용자 결정). 비에이전트·원 논문 고정 설정의 AgenticIR 결과는 공통 사용 |
| RQ2 | 고정한 판단 신호와 실제 오류율의 일치·불일치(EasyOCR, B-MOD 난이도별). 열화 유형별·엔진 간 분석은 미충족으로 한계에 명시 |

주 비교표의 행과 열은 다음과 같다. 모든 행은 B-MOD valid의 같은 200장(seed 0), EasyOCR, 1회 실행을 사용하며, 여러 LLM이면 agent-base 에이전트 ± OCR-ACI 짝 행만 모델마다 반복하고, OpenHands·smolagents ± OCR-ACI는 로컬 주 모델에서만 실행한다(2026-11-22 사용자 결정). 제출 완료율·효율 지표는 이 표와 함께 보고한다.

| 구분 | 방법 | Model | CER | WER |
| --- | --- | --- | --- | --- |
| 에이전트 없음 | 무처리 | − | | |
| | 고정 파이프라인 | − | | |
| | Bui 등 | − | | |
| | DocRes | − | | |
| 복원 에이전트 | AgenticIR (재구현) | 원 논문 설정 | | |
| 범용 에이전트 | agent-base 에이전트 (ACI 없음) | LLM 1 | | |
| | agent-base 에이전트 + OCR-ACI (제안) | LLM 1 | | |
| | OpenHands (일반화 확인) | LLM 1 | | |
| | OpenHands + OCR-ACI (일반화 확인) | LLM 1 | | |
| | smolagents (일반화 확인) | LLM 1 | | |
| | smolagents + OCR-ACI (일반화 확인) | LLM 1 | | |

위에서 아래로 무처리 대비 각 방법의 CER/WER을 읽는다. agent-base 에이전트 ± OCR-ACI 짝 행의 차이는 제안 묶음(도구·지침·가드레일)의 효과로, OpenHands·smolagents ± OCR-ACI 짝 행의 차이는 같은 ACI의 일반화 확인으로 읽는다. 비에이전트·AgenticIR(재구현)과의 차이는 성능 비교로 읽으며 전처리·도구 공간과 재구현 차이를 함께 고려해 해석한다. AgenticIR ↔ agent-base + OCR-ACI의 판단 기준 차이도 같은 제약 아래 해석한다.

ACI 구성요소 ablation은 네 조건 모두 필수이며, 대표 에이전트인 agent-base 에이전트 + OCR-ACI를 대상으로 같은 모델·평가 대상·OCR 설정에서 비교한다. 아래 ablation 이름의 C는 agent-base 에이전트 + OCR-ACI를 가리킨다. 대상 이름만 2026-11-22 사용자 결정에 따라 바꾸었고, ablation 방식은 사용자 결정 대기다. ablation 구현·실행은 방식 토론(모든 실험 후) 뒤의 별도 단계다. 기본 구성(ablation 없는 OCR-ACI)의 구현·통합·train 파일럿·비용 추정·본 실험은 ablation과 독립적으로 진행·완료하며, 구현 시 구성요소(피드백, 가드레일, 파라미터 단계, 이력 요약)를 켜고 끌 수 있게 만들어 둔다(2026-11-22 사용자 결정).

| 조건 | agent-base 에이전트 + OCR-ACI에서 바꾸는 요소 |
| --- | --- |
| C−feedback | OCR 텍스트·신뢰도를 LLM에 숨김. 기존 `image_only`에 대응 |
| C−rollback | 유지·복구 가드레일을 꺼서 신호 확인 없이 첫 유효 계획을 채택하고 탐색 종료. 도구 구성은 그대로 둠. 기존 `no_reflection`에 대응 |
| C−discrete | 이산 3수준 대신 자유 파라미터 허용, 관련 입력 검사 완화. 기본 허용 범위는 도구별 단계 1~3 값 범위(9절 구성요소 전환). 세부 조정은 ablation 단계에서 정함 |
| C−history | 이력 요약 대신 전체 관찰 유지 |

ACI 없는 agent-base 에이전트의 실패 유형은 본 실험 전에 train 검증 분할에서 관찰·분류한다. 시각적 인상과 OCR 오류의 불일치, 과처리·복구 실패 등은 관찰 후보이며 아직 확인된 결과가 아니다. 관찰을 근거로 지침·프롬프트를 확정하고 테스트를 설계에 쓰지 않는다. CER/WER은 LLM 추출기 없이 C6의 결정적 계산을 사용한다.

사진당 에이전트 턴 수, 프롬프트 토큰(캐시 포함), 실행 시간, OCR·VLM 호출 수, 제출 완료율을 보고한다. 사진 그룹당 결정과 줄 단위 OCR 비용을 구분하고, 최종 채점 OCR을 포함한 집계 범위·캐시 토큰 집계·시간 측정 범위는 미정, 구현 시 확정해 모든 조건에 공통 적용한다. 무처리의 에이전트 비용은 발생하지 않는다.

테스트는 B-MOD valid에서 seed 0으로 고른 사진 200장이다(2026-11-20 사용자 결정). 이전 DDI 논문의 OpenHands agent가 과제당 프롬프트 약 38만 토큰을 썼던 점을 고려해, 전체 1,888장 × 조건 × LLM 실행 비용을 줄이기 위해 200장으로 정했다. 주 비교표의 모든 조건·LLM과 ablation은 같은 200장을 쓰고 결과에 사진 수·seed(200장, seed 0)를 표시한다. 이 200장이 본 실험이며 예비 결과로 표시하지 않는다. 예비 결과 표시는 easy 255줄처럼 본 실험 전의 작은 실행에만 쓴다. `select_photos`는 seed로 섞은 순서의 앞부분을 잘라 쓰므로, 기존 Oracle의 seed 0 앞 100장은 이 200장에 포함된다. 실행은 조건·모델별 1회로 확정했다(사용자 결정). 같은 사진에 대한 paired 비교를 수행하며 검정 방법은 미정, 구현 시 확정한다. 1회 실행이므로 반복 간 변동성은 평가하지 않는다. 사진 단위 검정이 C6의 코퍼스 CER/WER 계산을 대체하지 않는다.

### 현재 실행·분석 도구와의 경계

현재 `python -m preocragent experiment <run|report|failures|rq2>`는 자체 루프를 사용하며, 자체 루프 삭제에 따라 이 경로는 범용 에이전트 실행으로 바뀐다. `config/experiments/main.yaml`에는 B-MOD valid 전체 1,888장, 두 엔진(Tesseract는 실험 범위에서 제외)과 기존 두 ablation, Oracle 부분집합 설정이 있다. 이는 기존 설정이며 v0.4 실행 계획의 확정값이 아니다. 이번 문서 개정에서 코드·config는 바꾸지 않는다.

`report`는 `metrics.json`을 모아 `report.md`·`results.csv`에 난이도별 CER·전체 WER·사진당 OCR 및 VLM 호출 수·시간을 쓴다. 현재 시간은 모델 로딩을 뺀 사진 처리 구간이며, 부분 실행은 `(subset)`으로 표시하고 OCR 설정이 다르면 경고한다. 새 턴·토큰·제출 완료율·paired 검정 집계는 추가 구현 대상이다.

`rq2`는 고정된 신호 설정으로 상태 쌍 일치율, 무처리 대비 개선 판정 균형 정확도, 사진 안 점수–CER 순위 상관과 점수 기반 선택 CER을 평가한다. B-MOD에는 열화 유형 라벨이 없어 사진의 다수 난이도로 나눈다. `failures`는 무처리보다 CER이 늘어난 사진과 필터·점수 이력을 분석하고, 선택 사례에는 연구자가 사진을 보고 판단한 열화 특성을 정성 관찰로 붙인다(2026-11-23 사용자 결정). 작은 예비 표본과 본 실험 결과는 구분한다. 이번 RQ2는 EasyOCR 단일 엔진·B-MOD 난이도별 판단 신호 평가이며, 열화 유형별·OCR 엔진 간 분석은 미충족으로 논문 한계에 명시한다(2026-11-22 사용자 결정).

## 7. 미정 사항

### 결정됨

| 항목 | 결정 | 날짜 |
| --- | --- | --- |
| OCR 엔진 | EasyOCR만 사용한다. Tesseract는 실험 범위에서 제외하며 기존 보정·적합 결과는 기록으로만 남긴다 | 2026-11-21 |
| 합성 세트 | 만들지 않는다(API 비용). W5와 RQ1의 합성 세트 보고는 범위에서 제외한다 | 2026-11-21 |
| ACI 없는 범용 에이전트의 필터 코드 | 제공하지 않는다 | 2026-11-21 |
| 자체 루프 | `agent.py`, `run_agent.py`, 기존 agent YAML을 삭제한다. 상태·복구 로직을 새 ACI로 옮긴 뒤 삭제하고 CLI·dispatch·YAML·테스트 참조를 함께 정리한다 | 2026-11-21 |
| 추가 범용 에이전트 | 없음. 범용 에이전트 비교 대상은 OpenHands와 smolagents 두 개이며 mini-swe-agent·상용 CLI는 넣지 않는다 | 2026-11-21 |
| 발표 | 2026-12-01, 19장 이내 | 2026-11-21 |
| 최종 보고 | 2026-12-03 23:59까지, CVPR 논문 형식 보고서 | 2026-11-21 |
| 논문·발표 산출물 | 저장소 안에 두고 `.git/info/exclude`로 커밋에서 제외한다. 투고처 결정은 CVPR 형식 최종 보고로 대체한다 | 2026-11-21 |
| 제안 에이전트 | agent-base 에이전트 + OCR-ACI. agent-base는 의존성으로 설치하며 코드를 복사하지 않는다. 이름은 PreOCR-agent이고 프로젝트·저장소 이름도 PreOCR-agent로 바꾼다(GitHub `jwhitekim/PreOCR-agent`, 파이썬 패키지 `preocragent`) | 2026-11-22 |
| 주 비교표 행 | agent-base 에이전트(ACI 없음)와 + OCR-ACI 두 행을 추가한다. OpenHands·smolagents ± OCR-ACI는 같은 ACI의 일반화 확인 행이다. ablation 대상은 agent-base 에이전트 + OCR-ACI이다 | 2026-11-22 |
| AgenticIR | 공개 코드는 사용하지 않는다(라이선스 표기 없음). 논문 설명에 따라 재구현하고 논문·표에 '재구현(re-implementation)'으로 표기한다 | 2026-11-22 |
| LLM | 주 모델(주 비교표·ablation 전체)은 이 서버의 로컬 ollama 모델(`http://127.0.0.1:11434/v1`)이다. qwen3.8:27b와 qwen3.6:35b-a3b 중 하나를 train 파일럿의 도구 호출 성공률·시간으로 정하고 thinking 설정도 함께 고정한다. 여러 LLM 비교의 추가 모델은 게이트웨이의 claude-haiku-5.5와 gpt-5-nano이며 agent-base 에이전트 ± OCR-ACI 짝 행을 반복한다 | 2026-11-22 |
| API 비용 상한 | 게이트웨이 API 총액 $15 이내. 파일럿 실측 추정이 상한을 넘으면 실행 전에 사용자 승인을 받는다 | 2026-11-22 |
| 이미지·피드백 전달 | 원본 줄 몽타주는 과제 시작 메시지에 한 번 첨부하고, 도구 피드백은 모두 JSON 텍스트로 준다. W0에서 세 프레임워크 모두 성공한 경로만 쓰므로 smolagents 우회나 agent-base 수정이 필요 없다. 처리 후 이미지를 보여 주는 조건은 ablation 토론 후보로 둔다 | 2026-11-22 |
| rollback 표기 | OCR-ACI의 가드레일로 쓴다. SWE-agent의 linting 가드레일처럼 계획 시도 명령에 붙은 실수 방지 장치이며 ACI의 일부다. 논문에서는 "계획 시도 명령은 OCR 판단 점수가 오를 때만 적용된다"로 설명하고 LLM이 호출하는 도구로 쓰지 않는다 | 2026-11-22 |
| 연구실 GPU 사용 | 허락됨. 로컬 주 모델의 파일럿·본 실험에 V100 2장을 쓴다 | 2026-11-22 |
| 일정 핵심 경로 | 제안 짝 비교(agent-base ± OCR-ACI, 로컬 주 모델)와 RQ2를 일정상 반드시 지킬 핵심으로 둔다. 일반화 확인(OpenHands·smolagents), 추가 모델, AgenticIR 재구현은 축소 후보다 | 2026-11-22 |
| 실험 축소 | OpenHands·smolagents ± OCR-ACI 일반화 확인 행은 valid200(seed 0) 목록 중 50장 부분집합으로 줄이고, agent-base 핵심 행 뒤에 실행한다. 발표(12-01) 전에 끝나지 않으면 최종 보고에만 넣는다. 추가 LLM은 agent-base ± OCR-ACI 짝 행만, 게이트웨이 모델 1~2개로 하며 몇 개를 쓸지는 파일럿 비용 추정 뒤 정한다. AgenticIR 재구현은 줄이지 않는다 | 2026-11-26 |
| 논문 3절의 에이전트 서술 | 방법론은 OCR-ACI만 소개하고, 에이전트 프레임워크와의 결합은 3절에서 한두 문장으로 둔다(8절과 같음) | 2026-11-22 |
| 실패 분석의 열화 서술 | 악화 사례는 필터·판단 신호 이력으로 분석하고, 선택 사례에는 연구자가 사진을 보고 판단한 열화 특성을 정성 관찰로 붙인다. B-MOD에 열화 라벨이 없어 유형별 집계 수치는 내지 않는다 | 2026-11-23 |
| 주 모델 | qwen3.8:27b, thinking 끔(`reasoning_effort.local: none`). 2026-11-26 train 파일럿(6장)에서 35b-a3b는 ACI 행 6장 모두 미제출, 27b는 3장 제출 | 2026-11-30 |
| 27b 지각 모듈 ollama 파싱 HTTP 500 | (b) 모델 별칭. agent-base 행은 ollama 도구 호출 파서를 끈 `qwen3.8-27b-noparse`(같은 가중치, `PARSER none`)로 실행한다. agent-base는 도구 호출 형식이 아니라 JSON 텍스트로 주고받으므로 파서가 필요 없다. 처음에는 (a) 누락 채점으로 시작했으나 valid ACI 행 150장 중 127장이 오류여서 중단했고, 별칭은 train 7장에서 오류 0건이었다. OpenHands·smolagents는 도구 호출 형식을 쓰므로 원래 qwen3.8:27b를 쓴다. 이미지 전달은 9절에서 재검증했다 | 2026-11-30 |
| AgenticIR 모델 | 원 논문 모델(DepictQA·GPT-4) 대신 VLM·LLM 모두 qwen3.8:27b로 대체해 실행하고 대체 모델로 표기한다(`stand_in: true`) | 2026-11-30 |
| 본 실험 비용 | 승인. 게이트웨이 추가 모델 claude-haiku-5.5·gpt-5-nano 두 개 모두 실행(추정 중심 약 $3.8, 상한 약 $8, 충전 뒤 잔액 $12.76). 로컬 GPU는 순차 약 50시간을 네 갈래 병렬로 실행. Gemini는 넣지 않는다 | 2026-11-30 |

### 사용자 결정 필요

에이전트가 임의로 값을 정하지 않는다. W0에서 결정 내용·날짜·영향받는 작업을 이 절에 기록하고 tasks의 결정 항목을 갱신한다. 결정 전에는 해당 선택에 의존하는 실행을 시작하지 않으며, 독립 작업은 계속할 수 있다.

| 항목 | 보류할 의존 작업 |
| --- | --- |
| ablation 방식(C−feedback·C−rollback·C−discrete·C−history) | 네 ablation 실행. 6절 표의 행 내용은 그대로 두며, 방식은 다른 구현·실험을 마친 뒤 마지막에 사용자와 토론해 정한다(2026-11-22 사용자 결정) |
| 발표 수치 확정일(사용자가 나중에 지정) | 발표 수치 확정만 보류한다. 축소는 2026-11-26에 결정했다(7절 「실험 축소」) |
| 발표 템플릿 수령 | 발표 최종 편집·내보내기(템플릿은 사용자가 나중에 제공) |

### 구현·검증으로 확정 가능

기술값은 미정, 구현 시 확정한다. 논문·발표 관련 값은 미정, 작성 시 확정한다. 결과에 영향이 있는 값은 train 검증 파일럿에서 정하고 테스트 전에 고정한다.

- OpenHands 최대 턴·시간 제한·공통 과제문은 확정했다(4절, 2026-11-29). 버전과 모델별 비전 전달 설정은 W0에서 확정했다(9절).
- smolagents 코드 실행기 종류, 세 프레임워크의 지침 전달 방식. 최대 스텝은 20으로 확정했다(4절). 격리 방식은 9절에서 정했다. 버전과 images 인자 전달은 W0에서 확정했다(9절).
- AgenticIR의 원 논문 LLM·VLM 버전·도구 가중치·설정과 줄 이미지 입력 처리. 모델 대체는 사용자 결정 후 반영.
- C−discrete 범위·검사 완화, 파일럿 규모·분류, paired 검정 방법, 턴·캐시 토큰·시간·OCR 비용 집계.
- 원칙 이름·개수와 구체 확정 일정은 미정, 파일럿 관찰 후 작성 시 확정한다.
- 논문·발표의 실제 저장 경로는 미정, 작성 시 확정한다. 저장소 안에 두고 커밋에서 제외하는 정책은 확정했다(8절).
- 공통 과제문·OCR-ACI 지침 문안과 버전. train 파일럿에서 고치고 본 실험 전에 고정한다.
- 관련 연구 문헌 목록·참고문헌 형식·정성 예시의 사진 선택 기준은 미정, 작성 시 확정한다.

## 8. deliverables: 논문과 발표

원칙과 실패 후보의 배경은 [proposal.md](proposal.md#논문-구성과-이전-논문-대비-개선), 요구사항은 [deliverables spec](specs/deliverables/spec.md)에서 관리한다. 아래 P1–P4는 파일럿 관찰 전의 후보 식별자이며, 대응은 관찰 후 원칙을 확정할 때 다시 확인한다.

| 원칙 후보 | 대응 도구·동작 | 대응 ablation과 제거 범위 |
| --- | --- | --- |
| P1 행동 | 계획 시도: 이산 파라미터와 입력 검사 | C−discrete: 자유 파라미터 허용과 관련 검사 완화 |
| P2 피드백 | 사진 보기·계획 시도: OCR 텍스트·신뢰도·판단 점수의 구조화 피드백 | C−feedback: OCR 텍스트·신뢰도만 숨김 |
| P3 상태·가드레일 | 계획 시도에 내장된 가드레일(계획 검사·유지·복구·탐색 종료)과 제출: 최고 상태 확정 | C−rollback: 유지·복구 가드레일만 끄고 첫 유효 계획을 채택한 뒤 종료 |
| P4 이력 관리 | 상태·이력 조회: 현재 최고 상태와 시도 요약 | C−history: 요약 대신 전체 관찰 유지 |

이 표는 6절의 필수 네 ablation을 원칙 후보와 연결한다. C−feedback은 판단 점수까지 제거하는 실험이 아니며, C−rollback은 입력 검사 등 가드레일 전체를 제거하지 않는다. 각 결과는 실제 제거한 구성요소의 범위에서 해석하고 원칙 전체의 독립적인 인과 효과로 단정하지 않는다.

본문은 2절의 관찰·원칙, 3절의 OCR-ACI(도구와 가드레일), 4절의 검증 결과를 잇는다. 방법론은 SWE-agent처럼 ACI만 소개하고, 에이전트 프레임워크와의 결합은 3절에서 한두 문장으로 둔다. 런타임은 실행 경계만 짧게 설명하고 Docker 등 런타임 구성·버전과 재현 절차는 판단 신호·비교군 보정 세부와 함께 부록에 둔다. 발표 pptx의 전개 순서는 proposal의 계획을 따르며 결과 표·수치는 논문과 같은 확정 기록에서 가져온다.

| 그림·표 후보 | 연결할 근거 |
| --- | --- |
| 주 비교표 | 비에이전트·AgenticIR·범용 에이전트 짝 행의 CER/WER과 제출 완료율·효율 기록 |
| 원칙별 ablation 표 | 후보 원칙, 실제 제거 범위, agent-base 에이전트 + OCR-ACI 대비 정확도·비용 차이 |
| 실패 사례 표 | 2절에는 train 파일럿 기록, 4절에는 테스트 실패 분석을 구분하여 제시 |
| 아키텍처 그림 | 범용 에이전트(agent-base·OpenHands·smolagents) → 공통 OCR-ACI 도구 → 전처리·공통 OCR·판단 신호 → 유지·복구·제출 경계 |
| 정성 예시 그림 | 같은 사진의 무처리·AgenticIR·범용 에이전트 ± OCR-ACI 결과 이미지와 OCR 텍스트. 선택 기준을 함께 밝힘 |

관련 연구는 세 범주로 정리한다. 복원 에이전트(AgenticIR, RestoreAgent, Restore-R1 등)는 판단 기준, 문서 복원과 OCR 전처리(DocRes, Bui 등, PreP-OCR, DocIntent 등)는 에이전트 탐색·OCR 기준 판단 여부와 목표, 에이전트와 ACI(SWE-agent, CodeAct, OpenHands, smolagents, WebGPT 등)는 다루는 과제를 비교축으로 둔다. 각 범주의 실제 특성은 문헌 조사로 확인한다. 목록은 2026-11-20 대화에서 찾은 후보이며 새로움 주장 전에 보완한다.

산출물은 저장소 안에 두되 `.git/info/exclude`로 커밋에서 제외한다(2026-11-21 사용자 결정). 실제 저장 경로는 작성 시 확정한다. `paper/`와 `slides/`는 위치 후보이며 확정 경로가 아니다.


## 9. 작업 간 인터페이스와 검증 인계

W0가 2026-11-23에 아래 공통 경계를 확정했다(리더 결정). W1·W2·W3는 이 절의 경로·이름·필드만 쓴다. 바꿔야 하면 리더에게 후보와 이유를 보내고, 리더가 이 절을 고친 뒤 관련 묶음에 알린다. 아래 JSON은 형식 예시이며 값은 지어낸 것이다.

| 공통 경계 | 확정 위치 |
| --- | --- |
| 경로와 소유 | 아래 「경로와 소유」 |
| 도구 API | 「실행 구조」, 「줄 ID와 몽타주」, 「도구 API」 |
| 이미지 전달 | 「W0 이미지 전달 검증 결과」(2026-11-22) |
| 제출 | 「제출과 종료 상태」 |
| 실행 기록 | 「실행 기록」 |
| 실행 구분 | 「실행 구분과 재개」 |
| 실행 환경 | 「실행 환경」(2026-11-22) |

### 경로와 소유

| 경로 | 내용 | 소유 |
| --- | --- | --- |
| `preocragent/aci/` | OCR-ACI. `session.py`(사진 세션 상태·가드레일), `server.py`(로컬 HTTP 서버), `client.py`(도구 클라이언트), `montage.py`(줄 몽타주) | W1 |
| `config/aci/default.yaml` | 예산·종료 한도·몽타주 줄 수·구성요소 전환 기본값 | W1 |
| `config/aci/instructions_v<N>.md` | OCR-ACI 지침 문안. + OCR-ACI 행에만 전달 | W2 |
| `preocragent/runners/` | 실행기. `task.py`(과제 디렉터리 준비·격리), `grade.py`(제출 수집·공통 OCR 채점·기록), `agent_base.py`·`openhands.py`·`smolagents.py`(프레임워크별 실행) | W2 |
| `config/runners/task_v<N>.md`, `config/runners/<framework>.yaml` | 공통 과제문, 프레임워크별 실행 설정(최대 턴·시간 한도·temperature 등) | W2 |
| `preocragent/run/experiment.py`, `config/experiments/` | 실행 행렬·재개·집계 | W3 |
| `tests/test_aci.py`, `tests/test_runners.py`, `tests/test_experiment.py` | 각 묶음의 새 테스트 | W1, W2, W3 |

0절의 후보 경로(`ocraci/`, `runtime/`, `microagent/`, `agent_runner/`)는 위 경로로 대체한다. `preocragent` 아래에 두어 `pyproject.toml`의 패키지 탐색을 바꾸지 않기 위해서다. `preocragent/aci/__init__.py`와 `client.py`는 표준 라이브러리만 import한다. 그래서 + OCR-ACI 도구는 어느 프레임워크 환경에서도 `client.py` 하나만 있으면 되고, 판단용 OCR은 `.venv`의 ACI 서버가 맡는다. ACI 없는 행이 쓰는 OpenCV·EasyOCR(4절 행 정의)은 W2가 각 프레임워크 환경(`.venv`, `.tools/venvs/oh`, `.tools/venvs/smol`)에 설치하며, 짝 행이 같은 환경을 쓰도록 + OCR-ACI 행에도 그대로 둔다.

### 실행 구조

사진 1장이 과제 1개다. 실행기(W2)는 과제마다 다음 순서로 진행한다.

1. 저장소 밖 `/tmp/preocr_tasks/<run_id>/<photo_id>/task/`에 과제 디렉터리를 만들고 그 사진의 줄 이미지만 `task/lines/<line_id>`로 복사한다. 몽타주를 `task/montage.png`로 만든다. 정답·전사 목록·다른 사진·보정 산출물·trajectories는 넣지 않는다(C4).
2. + OCR-ACI 행이면 `.venv`에서 ACI 서버를 띄운다: `.venv/bin/python -m preocragent.aci.server --task-dir <task> --engine easyocr --signals config/judgment/easyocr.yaml --config config/aci/default.yaml --port-file <photo_dir>/aci_port`. 서버는 `127.0.0.1`의 빈 포트에 묶이고 포트 번호를 파일에 쓴다. `task/lines/`만 읽으며 EasyOCR 인스턴스 하나를 가진다.
3. 프레임워크 프로세스를 아래 「격리 실행」대로 샌드박스 안에서 띄우고, 과제 시작 메시지(과제문과 몽타주 1장)를 보낸다. + OCR-ACI 행은 지침과 네 도구를 더 준다. 실행기는 샌드박스 밖에서 포트 파일을 읽어 환경 변수 `PREOCR_ACI_URL`(`http://127.0.0.1:<port>`)로 넘긴다. 포트 파일은 샌드박스에 연결하지 않는다. 도구 함수는 `client.py`로 서버를 호출하고, 서버 응답 JSON 문자열을 그대로 도구 결과로 돌려준다.
4. 종료 후 샌드박스 밖에서 제출을 수집해 공통 OCR로 채점하고 기록을 쓴다. ACI 서버는 과제가 끝나면 종료하며, 시도 이력을 `attempts.jsonl`로 넘긴다.

격리 실행: 프레임워크 프로세스 전체를 `bwrap`으로 띄운다. 연결하는 경로는 다음뿐이며, 모두 원래 경로 그대로 연결한다.

| 경로 | 권한 | 용도 |
| --- | --- | --- |
| `task/` | 쓰기 | 과제 입력·제출 |
| `<photo_dir>/agent_log/` | 쓰기 | 프레임워크 자체 로그 |
| `/home/prml/anaconda3` | 읽기 | 세 환경의 기반 인터프리터(`.venv`는 시스템 패키지도 쓴다) |
| 해당 프레임워크 환경 디렉터리 하나(`.venv`, `.tools/venvs/oh`, `.tools/venvs/smol`) | 읽기 | 프레임워크 패키지. 저장소 안이지만 이 디렉터리만 연결한다 |
| `/home/prml/workspace/agent-base` | 읽기 | agent-base 수정 반영형 설치의 소스(agent-base 행만) |
| `preocragent/__init__.py`, `preocragent/aci/` | 읽기 | 도구 클라이언트 import(+ OCR-ACI 행만) |
| `~/.EasyOCR` | 읽기 | EasyOCR 모델(ACI 없는 행이 OCR을 쓸 때) |
| `/dev/nvidia*` | 장치 | ACI 없는 행의 EasyOCR GPU 실행(채점과 같은 `gpu=True` 설정) |
| `/usr`, `/lib*`, `/etc`의 인증서·DNS, `/proc`, `/tmp`(새 tmpfs) | 읽기 | 시스템 |

저장소 루트, `data/`, `trajectories/`, 포트 파일, 홈 디렉터리의 다른 경로는 연결하지 않는다. 환경 변수는 비우고(`--clearenv`) `PATH`, `HOME=task/`, `CUDA_VISIBLE_DEVICES`, `PREOCR_ACI_URL`(+ OCR-ACI 행), 게이트웨이 모델일 때 `OPENAI_BASE_URL`·`OPENAI_API_KEY`만 넘긴다. 로컬 모델은 `OPENAI_BASE_URL=http://127.0.0.1:11434/v1`을 넘긴다. 작업 디렉터리는 `task/`다. 네트워크는 로컬 LLM·게이트웨이·ACI 서버 호출에 필요하므로 공유한다. W2는 샌드박스 안에서 `ls`·파일 열기로 `data/b-mod`와 저장소가 보이지 않는지 확인하는 테스트를 둔다. 프롬프트 금지만으로 격리를 대신하지 않는다.

프레임워크별 연결:
- agent-base: `perception=PerceptionModule(llm=llm)`을 넘기고, 실행기의 Environment는 첫 관찰(`observe(1)`, agent-base 루프는 `step`을 1부터 센다)에만 몽타주를 `Observation.images`로 내고 이후에는 이미지 없이 낸다. 성공한 도구 출력은 계획 입력에 단기 메모리로 200자까지만 들어가므로(`memory.py:25`), 직전 도구 출력 전체(성공·실패 모두, 실패 출력은 agent-base가 따로 1500자로 잘라 넣는다)를 `FeedbackItem(passed=True, actual=출력)`으로 내는 provider를 붙이고 `FieldMask(show_passed=True)`, `feedback_every_step=True`로 둔다. 짝 행(ACI 없음)에도 같은 provider를 둔다. `AgentConfig.log_dir`는 `<photo_dir>/agent_log/`다. `success`는 제출 판정에 쓰지 않는다.
- smolagents: `agent.run(task, images=[PIL.Image])`로 몽타주를 첫 실행에만 넘긴다.
- OpenHands: 첫 사용자 `Message`에 `ImageContent`로 넣는다. 로컬 모델은 `capability_overrides`의 비전·reasoning·sampling 설정을 켠다(아래 W0 결과). 도구 결과의 이미지(`file_editor view`)는 요청 경계에서 텍스트 자리표시로 바꾸므로(`tool_result_images: drop`) 몽타주는 첫 사용자 메시지에만 남는다.

채점 OCR은 실행기 프로세스의 엔진 인스턴스 하나로 모든 조건에 같게 한다(C3). ACI 서버의 OCR은 판단 신호 계산용이며 채점에 쓰지 않는다. 두 인스턴스는 같은 `make_engine("easyocr")` 설정을 쓰고, 그 설정값을 기록에 남긴다.

### 줄 ID와 몽타주

- 줄 ID는 B-MOD 파일명(`Line.line_id`, 예: `6e0c439b….jpg_rec_l0003.jpg`)을 그대로 쓴다. 도구 응답의 줄 목록은 줄 ID 오름차순이다.
- 몽타주는 줄 ID 오름차순에서 최대 `montage_lines`(기본 6)줄을 고른다. 고르는 인덱스는 `round(linspace(0, n−1, k))`에서 중복을 뺀 값이다. 고른 줄을 위에서 아래로 이어 붙이고 줄 사이에 흰 여백 8px을 둔다. 다른 표시는 그리지 않는다. 함수는 `preocragent.aci.montage.make_montage(images, max_lines) -> (png_bytes, line_indices)`이며, `images`는 줄 ID 순서의 numpy 배열(회색조 또는 BGR) 목록이다.
- 전처리·OCR·판단 점수·제출·채점은 표시 여부와 관계없이 사진의 모든 줄을 쓴다.

### 도구 API

+ OCR-ACI 행의 LLM이 호출하는 도구는 다음 네 개다. 모두 JSON 텍스트를 반환하고 이미지를 반환하지 않는다.

| 도구 | 인자 | 동작 |
| --- | --- | --- |
| `view_photo()` | 없음 | 현재 최고 상태의 줄별 OCR 결과, 허용 도구 목록과 단계별 실제 값, 예산 상태 |
| `try_plan(plan)` | 계획 | 계획 검사 → 원본에 적용 → OCR → 판단 점수 → 유지·복구 |
| `get_history()` | 없음 | 최고 상태와 시도별 계획·점수·결과 요약 |
| `submit()` | 없음 | 현재 최고 상태의 계획을 제출로 확정 |

계획은 `[{"tool": "resize", "level": 2}, {"tool": "otsu", "level": 2}]` 형식의 목록이나 `"resize:2,otsu:2"` 문자열이다(`tools.filters.parse_plan`). 빈 목록, 빈 문자열, `"none"`(대소문자 무시)은 무처리다. `parse_plan("none")`은 `Step("none", 2)`를 만들고 계획 검사에서 알 수 없는 도구 오류가 나므로, 서버가 `parse_plan` 전에 무처리로 바꾼다. 최대 3단계다.

`view_photo()` 응답:

```json
{"photo_id": "6e0c…505", "n_lines": 9, "montage_line_ids": ["…l0001.jpg", "…l0003.jpg", "…l0004.jpg", "…l0006.jpg", "…l0007.jpg", "…l0009.jpg"],
 "best": {"attempt": 0, "plan": "none", "score": 0.612,
          "lines": [{"line_id": "…l0001.jpg", "text": "Total amount due", "confidence": 0.83}]},
 "tools": [{"tool": "resize", "category": "scale", "description": "Upscale (cubic)",
            "levels": {"1": {"scale": 1.5}, "2": {"scale": 2.0}, "3": {"scale": 3.0}}}],
 "budget": {"attempts_used": 1, "attempts_max": 6, "no_improve_streak": 0, "format_errors": 0},
 "finished": false, "finished_reason": null}
```

`try_plan(plan)` 응답:

```json
{"status": "rolled_back", "attempt": 2, "plan": "resize:2,otsu:3",
 "applied": [{"tool": "resize", "level": 2, "params": {"scale": 2.0}}, {"tool": "otsu", "level": 3, "params": {"offset": 1.1}}],
 "score": 0.574, "best_score": 0.655, "best_attempt": 1, "improved": false,
 "signals": {"confidence": 0.71, "n_chars": 142, "n_tokens": 31, "n_dict": 15, "dict_ratio": 0.48},
 "lines": [{"line_id": "…l0001.jpg", "text": "Tota1 amount due", "confidence": 0.64}],
 "budget": {"attempts_used": 3, "attempts_max": 6, "no_improve_streak": 1, "format_errors": 0},
 "finished": false, "finished_reason": null, "error": null,
 "message": "Score did not improve. The best state (attempt 1) is kept."}
```

| `status` | 조건 | OCR | 예산 | 카운터 |
| --- | --- | --- | --- | --- |
| `kept` | `signals.improved`가 참 | 함 | +1 | 무개선 연속 0으로 |
| `rolled_back` | 개선 아님. 최고 상태의 계획·줄별 OCR·신호·점수를 유지 | 함 | +1 | 무개선 연속 +1 |
| `rejected` | `error`가 `invalid_plan`(알 수 없는 도구·단계, 4단계 이상, 형식 오류) 또는 `duplicate_plan`(이미 시도한 계획) | 안 함 | 그대로 | 형식 오류 +1 또는 무개선 연속 +1 |
| `finished` | 탐색이 이미 끝남 | 안 함 | 그대로 | 그대로. `message`로 제출을 안내 |

판단 점수와 `signals.improved`는 항상 시도 0(무처리)의 사진 신호를 `reference`로 넘겨 계산한다. 빠뜨리면 보정 설정의 커버리지 항이 조용히 꺼진다. 시도 0은 세션 시작 때 평가한 무처리이며 예산 1회를 쓴다. `finished_reason`은 `budget`(예산 6회 사용), `no_improvement`(무개선 연속 2회), `format_errors`(형식 오류 3회째), `submitted` 중 먼저 일어난 것이다. 동점은 먼저 도달한 상태를 유지한다. 값은 `config/aci/default.yaml`에 있고 train 검증에서만 바꾼다. 응답 필드 이름은 `rejected`·`finished`에서도 같고, 해당하지 않는 값은 `null`이다.

`get_history()` 응답:

```json
{"best": {"attempt": 1, "plan": "bg_normalize:2", "score": 0.655},
 "attempts": [{"attempt": 0, "plan": "none", "status": "kept", "score": 0.612},
              {"attempt": 1, "plan": "bg_normalize:2", "status": "kept", "score": 0.655},
              {"attempt": 2, "plan": "resize:2,otsu:3", "status": "rolled_back", "score": 0.574}],
 "budget": {"attempts_used": 3, "attempts_max": 6, "no_improve_streak": 1, "format_errors": 0},
 "finished": false, "finished_reason": null}
```

`submit()` 응답은 `{"status": "submitted", "attempt": 1, "plan": "bg_normalize:2"}`이다. 서버는 `task/submission.json`에 `{"kind": "plan", "plan": [{"tool": "bg_normalize", "level": 2}], "attempt": 1}`을 쓴다. 다시 부르면 같은 응답을 돌려준다. 제출 뒤의 `try_plan`은 `finished`다.

서버 HTTP는 `POST /view_photo`, `/try_plan`(본문 `{"plan": …}`), `/get_history`, `/submit`이다. 응답 본문은 위 JSON 그대로이며, 서버 내부 오류는 HTTP 500과 `{"error": "internal", "message": …}`로 돌려준다. `client.py`는 같은 이름의 함수 네 개를 제공하고 서버 주소를 환경 변수 `PREOCR_ACI_URL`에서 읽는다. 실행기는 에피소드가 끝난 뒤 도구가 아닌 `POST /run_record`로 `best`·`budget`·`finished_reason`·`submitted`(`submit()` 응답 또는 `null`)를 읽는다. 이 엔드포인트는 구성요소 전환의 영향을 받지 않는다. 제출 여부는 `submitted`로 판정한다. `finished_reason`은 먼저 일어난 종료 이유를 유지하므로, 자동 종료(`budget` 등) 뒤에 `submit()`을 부르면 `submitted`로 바뀌지 않는다(2026-11-25 train 파일럿에서 확인).

구성요소 전환(AciComponentToggles)은 `config/aci/default.yaml`의 `components`에 둔다. 기본값은 모두 `true`다.

| 키 | `false`일 때 |
| --- | --- |
| `feedback` | `view_photo`·`try_plan` 응답에서 `lines`·`signals`를 뺀다. `score`와 나머지 필드는 남긴다 |
| `guardrail` | 유지·복구를 끈다. 첫 유효 계획을 신호 확인 없이 채택(`status: "kept"`)하고 `finished_reason: "budget"`으로 탐색을 끝낸다. 계획 검사는 남긴다 |
| `discrete_levels` | 새로 만드는 경로다(현재 `Step`은 단계만 받는다). 계획 단계가 `{"tool": …, "params": {…}}`를 받는다. 각 값은 그 도구의 단계 1~3 값 범위 안이어야 하며 벗어나면 `invalid_plan`이다 |
| `history_summary` | `get_history`를 도구 목록에서 빼고, 서버는 호출되면 `{"error": "disabled"}`를 돌려준다 |

ablation 조건별 세부 조정은 방식 토론 뒤에 정한다(6절). 기본 구성의 완료 조건은 각 키를 하나씩 껐을 때 위 동작만 바뀌고 나머지 응답이 같은 것이다.

### 제출과 종료 상태

| 행 | 제출 방법 | 수락 조건 | 채점 입력 |
| --- | --- | --- | --- |
| + OCR-ACI | `submit()` 호출 → `task/submission.json` | 한도 전에 파일이 생김 | 원본 줄 이미지에 `apply_plan(plan)` 적용 |
| ACI 없음 | `task/out/<line_id>.png`에 줄별 전처리 이미지를 쓰고 마지막에 빈 파일 `task/out/SUBMIT`을 만든다 | 한도 전에 `SUBMIT`이 생김 | 읽은 이미지 그대로(컬러면 엔진이 회색조로 바꾼다) |

- 제출 방법은 각 행의 과제문·지침에 적는다. 짝 행의 과제문은 같고, 제출 방법 문단만 행에 맞게 다르다. 이 차이는 + OCR-ACI 묶음에 포함된다.
- ACI 없는 행에서 `SUBMIT`은 있는데 어떤 줄 PNG가 없거나 `cv2.imread`로 읽히지 않으면 그 줄만 누락이다. `SUBMIT`이 없으면 파일이 있어도 미제출이다. + OCR-ACI 행도 내부 최고 상태만 있고 `submit()`이 없으면 미제출이다.
- ACI 없는 행의 제출 이미지는 원본 줄 이미지에서 만든 전처리 결과여야 한다(과제문에 적는다). 실행기는 제출 이미지마다 원본과의 종횡비 차이와, 같은 크기로 맞춘 회색조 원본과의 정규화 상호상관을 기록한다. 종횡비가 5% 넘게 다르거나 상관의 절댓값이 0.2 미만이면 `suspect`로 표시해 채점은 하되 보고서에서 따로 세고 리더가 사례를 직접 확인한다. 극성을 반전한 이진화(음의 상관)는 정상 전처리로 본다. 기준값은 train 파일럿으로 정했다(2026-11-29). 빈 이미지·노이즈 이미지를 잡는 장치이며, 같은 크기로 글자를 다시 그려 넣은 이미지(전사 우회)는 이 검사만으로 잡지 못한다.
- 누락 줄은 빈 예측으로 삭제 오류 채점한다(C6). 에이전트의 종료 표시(agent-base의 `success` 등)는 제출 판정에 쓰지 않는다.

| `status` | 뜻 | 채점 |
| --- | --- | --- |
| `submitted` | 한도 전에 제출 | 제출 줄은 채점, 빠진 줄은 누락 |
| `not_submitted` | 에이전트가 끝났지만 제출 없음 | 모든 줄 누락 |
| `turn_limit`, `time_limit` | 제출 전에 최대 턴·시간 한도 도달 | 모든 줄 누락 |
| `error` | 실행기·모델 서버 등 인프라 오류 | 모든 줄 누락. 재개 때 다시 실행하며 최대 2회 재시도 후에도 오류면 그대로 둔다. 보고서는 `error` 사진 수를 조건별로 따로 적는다 |

### 실행 기록

사진마다 `<photo_dir>/record.json` 하나와 채점 결과 `<photo_dir>/lines.jsonl`(1절 `lines.jsonl`과 같은 필드)을 쓴다. + OCR-ACI 행은 실패 분석용으로 `<photo_dir>/attempts.jsonl`도 쓴다. 한 줄에 시도 하나이며 필드는 `attempt`, `plan`, `status`, `error`, `score`, `signals`, `lines`(줄별 `line_id`·`text`·`confidence`)다. ACI 서버가 세션 동안 모아 종료 때 실행기에 넘긴다. ACI 없는 행은 내부 시도를 알 수 없으므로 이 파일이 없다. RQ2는 이 파일을 쓰지 않고, 고정 후보 계획으로 따로 수집한다(6절).

```json
{"key": {"condition": "agentbase_aci", "model": "qwen3.8:27b", "engine": "easyocr",
         "config_hash": "3f9a1c0b7e2d", "rep": 0, "photo_id": "6e0c…505"},
 "split": "valid", "line_ids": ["…l0001.jpg", "…", "…l0009.jpg"], "date": "2026-11-25T14:03:11+09:00",
 "framework": "agent-base", "framework_version": "51e5bad", "model_endpoint": "local",
 "engine_settings": {"engine": "easyocr", "version": "1.7.2", "lang": "en", "gpu": true}, "status": "submitted", "run_attempts": 1,
 "submission": {"kind": "plan", "plan": "bg_normalize:2", "n_lines_submitted": 9},
 "turns": 7, "tokens": {"prompt": 18234, "completion": 1022, "cached_prompt": null},
 "wall_time_s": 84.2, "llm_calls": 14, "ocr_calls": {"search": 36, "grade": 9},
 "aci": {"best_attempt": 1, "best_score": 0.655, "finished_reason": "no_improvement", "attempts_used": 4},
 "error": null}
```

- `tokens`는 프레임워크가 알려 준 모델 사용량의 합이다. 캐시 토큰을 알려 주지 않으면 `null`이다. 집계 범위 세부는 6절을 따른다.
- `run_attempts`는 같은 키로 실행한 횟수다(처음 1, 오류 재시도마다 +1).
- `engine_settings`는 `make_engine(...).settings()`의 전체 값이다(예시는 일부 필드만 보인다). `ocr_calls.search`는 OCR을 실행한 시도 수 × 줄 수다.
- `llm_calls`는 실제 모델 요청 수다. agent-base는 턴마다 지각·계획 모듈을 따로 호출하므로 턴 수보다 많다. `aci`는 ACI 없는 행에서 `null`이다.
- `framework_version`은 agent-base 커밋 SHA, openhands-sdk·smolagents 패키지 버전이다.

### 실행 구분과 재개

- 공통 사진 목록은 `config/experiments/valid200_seed0.txt`이다. 한 줄에 photo_id 하나이며 `select_photos(load_split('data/b-mod', 'valid'), max_photos=200, seed=0)`의 사진 순서를 따른다. W3가 만들고 커밋한다.
- 출력 경로(`<photo_dir>`)는 `trajectories/W3/runs/<condition>/<model_slug>/<engine>/r<rep>/<photo_id>/`이다. `condition`은 `agentbase`, `agentbase_aci`, `openhands`, `openhands_aci`, `smolagents`, `smolagents_aci`이고, ablation 조건 이름은 ablation 단계에서 더한다. `model_slug`는 모델 ID의 `/`·`:`를 `-`로 바꾼 값이다.
- `config_hash`는 정렬한 JSON `{과제문 버전, 지침 버전(ACI 행), 프레임워크 이름·버전(agent-base 커밋 SHA 또는 패키지 버전), 프레임워크 설정 파일 내용, ACI 설정 파일 내용(ACI 행), 몽타주 줄 수(ACI 설정의 `montage.max_lines`, 모든 행), 판단 신호 설정 파일 md5, 엔진 설정, 모델 ID, temperature}`의 sha256 앞 12자다. 프레임워크 버전이 바뀌면 해시가 달라져 이전 결과를 재사용하지 않는다.
- 재개 키는 `key`의 여섯 값이다. 같은 경로에 키가 모두 같은 `record.json`이 있을 때, `status`가 `error`가 아니고 `lines.jsonl`도 있으면 완료로 보고 건너뛴다. `status`가 `error`이면 `run_attempts`(같은 키의 실행 횟수)가 3 미만일 때만 다시 실행하고, 3이면 최종 오류로 두고 건너뛴다. `lines.jsonl`이 없는 비오류 기록은 채점만 다시 한다(제출물이 남아 있으면 에이전트를 다시 돌리지 않는다). 경로는 같은데 `config_hash`가 다르면 덮어쓰지 않고 실행을 거부한다. 설정이 바뀌면 `rep`나 출력 루트를 새로 정해 다시 돌린다.
- 실험 manifest의 과제문·지침·ACI 설정·판단 신호·프레임워크 설정 경로는 실행기가 읽는 파일(`config/runners/<framework>.yaml`과 그 안의 버전, `config/aci/default.yaml`, `config/judgment/<engine>.yaml`)과 같아야 한다. 다르면 `experiment run`(dry-run 포함)이 그 셀을 거부한다. 다른 설정으로 돌리려면 실행기 설정 파일과 버전을 바꾼다(새 `config_hash`).
- 집계(W3)의 기준 줄 목록은 `load_split('data/b-mod', 'valid')`에서 공통 목록 사진의 모든 줄(`line_id`·난이도·정답)이다. 평가 쪽 코드이므로 정답을 읽어도 된다(C4는 에이전트 실행 환경을 제한한다). 예측은 각 사진의 `lines.jsonl`에서 읽고, 기록이 없는 사진과 빠진 줄은 `score_corpus`에 빈 예측으로 넘겨 누락으로 센다. 제출 완료율 분모는 그 행이 실행하는 목록의 사진 수다. OpenHands·smolagents ± OCR-ACI는 `config/experiments/valid50_seed0.txt`(`select_photos(valid, 50, seed 0)`, valid200의 부분집합)만 실행하고, 이 행의 채점·제출 완료율 분모·paired 비교는 이 50장 기준이다(2026-11-26).
- 비교군(W4)은 같은 공통 목록으로 `run_baseline`을 실행해(`baseline run --method <method> --engine easyocr --split valid --max-photos 200 --seed 0 --out trajectories/W4/runs/<method>/easyocr`) `trajectories/W4/runs/<method>/<engine>/`에 기존 형식(`lines.jsonl`·`metrics.json`·`predictions.txt`)으로 쓴다. `method`는 `none`, `fixed`, `bui`, `docres`, `agenticir`, `oracle`이다. W3는 이 경로를 같은 이름의 조건으로 읽고 모델 칸은 `−`로 둔다. AgenticIR은 `meta.describe.vlm/llm.stand_in`이 모두 false일 때만 원 논문 설정으로, 대체 모델이면 그 모델 이름과 대체 표시로 적는다. 비교군이 실패한 사진은 `lines.jsonl`에서 빠지고 `meta.failed_photos`에 남는다. W3는 그 사진의 모든 줄을 누락(빈 예측)으로 채점하고 행을 부분집합으로 보지 않으며, 출력 완료율은 agent 행의 제출 완료율과 다른 키(`completion_rate`)로 보고한다. `lines.jsonl` 사진과 실패 사진의 합이 목록과 같으면 같은 출력 경로로 다시 실행해 실패 사진만 재시도한다. 무처리(`none`)는 실패 분석의 기준이고, `oracle`은 주 비교표가 아니라 별도 상한으로 보고한다.

### 실행 환경 (2026-11-22 리더 결정)

| 항목 | 결정 | 이유 |
| --- | --- | --- |
| agent-base | 본 환경 `.venv`에 로컬 경로 수정 반영형으로 설치(`pip install -e /home/prml/workspace/agent-base`)하고 `pyproject.toml`에 의존성으로 선언한다. 실행 기록에 agent-base 커밋 SHA를 남긴다 | 원격에 푸시하지 않은 커밋이라 Git URL로 설치할 수 없다. 코드 복사는 금지다 |
| OpenHands·smolagents | 본 환경에 넣지 않고 별도 환경(`.tools/venvs/oh`의 openhands-sdk 1.63.1, `.tools/venvs/smol`의 smolagents 1.26.0)에서 실행한다. 실행기는 해당 인터프리터로 띄운다 | 한 환경에 넣으면 의존성이 충돌한다(OpenHands의 LiteLLM은 `huggingface-hub<2.0`, smolagents 환경은 2.4.0) |
| 환경 관리 담당 | `.venv` 설치와 `.tools/venvs/` 변경은 W2가 맡는다. 다른 묶음의 의존성 요청은 W2로 모은다 | 공유 환경을 여러 묶음이 바꾸면 서로의 회귀가 깨진다 |
| GPU | 로컬 LLM(ollama 서비스)은 서비스가 배치하는 대로 둔다. EasyOCR·DocRes 실행은 기본으로 GPU 1번(`CUDA_VISIBLE_DEVICES=1`)을 쓰고, 큰 실행 전에 `nvidia-smi`로 여유 메모리를 확인한다 | LLM과 OCR이 같은 GPU에 몰리면 메모리가 부족할 수 있다 |

### W0 이미지 전달 검증 결과 (2026-11-22)

입력: train `select_photos(load_split('data/b-mod', 'train'), max_photos=1, seed=0)` 사진 `6e0c439b6ee91bfd606bcee3d3649505`의 6줄 몽타주(966×426 PNG)와 맨 위에 그린 무작위 4자리 확인 신호. 신호 값은 프롬프트·파일명에 넣지 않았다. 요청 원문은 기록 프록시로 남겼다(`trajectories/W0/vision_check/runs/*.jsonl`, 커밋 제외). 모델: 로컬 ollama qwen3.8:27b·qwen3.6:35b-a3b(thinking 끔), 게이트웨이 claude-haiku-5.5·gpt-5-nano. 판정 기준은 `ocr-vision-check` 스킬을 따른다.

| 프레임워크·버전 | 전달 경로 | 판정(모델 4개) | 근거·조건 |
| --- | --- | --- | --- |
| agent-base 51e5bad | `Observation.images` → 지각 모듈 `generate(images=...)` | 4개 모두 성공 | 요청에 이미지 1항목, 4개 모두 신호를 맞힘 |
| agent-base 51e5bad | 계획 모듈 | 전달 없음(설계) | `planning.py:38`이 images를 넘기지 않아 계획 LLM은 지각 모듈의 텍스트 요약만 받는다 |
| smolagents 1.26.0 | `run(..., images=[PIL])` 사용자 입력 첨부 | 4개 모두 성공 | 요청에 이미지 1항목, 4개 모두 신호를 맞힘 |
| smolagents 1.26.0 | 도구 결과 이미지(PIL/AgentImage 반환) | 4개 모두 전달 실패 | `agents.py:1392-1399`가 이미지를 state에 저장하고 관찰에는 "Stored 'image.png' in memory." 문자열만 넣는다. 요청에 이미지 항목 없음 |
| OpenHands SDK 1.63.1 | 사용자 메시지 `ImageContent`, 도구 결과 `ImageContent` | 4개 모두 성공(조건부) | 로컬 모델은 litellm 메타데이터상 비전 미지원으로 판정돼 기본 설정에서는 이미지가 빠진다. `LLM(capability_overrides={"supports_vision": True})`로 켜야 전달되며, thinking 끄기에는 `supports_reasoning_effort`·`supports_sampling_params` override도 필요하다. 게이트웨이 모델은 기본 설정으로 전달된다(gpt-5-nano는 Responses API의 `input_image`) |

재검증(2026-11-30, 새 로컬 모델 별칭): `qwen3.8-27b-noparse`는 qwen3.8:27b와 같은 가중치·렌더러에 ollama 도구 호출 파서만 끈 별칭이다(`PARSER none`, 7절 「27b 지각 모듈 ollama 파싱 HTTP 500」). agent-base 51e5bad의 지각 모듈 직접 호출(A)과 에이전트 루프 전체(B, 최대 3스텝)를 같은 train 사진의 새 몽타주(966×438)와 새 확인 신호로 시험했다. 두 경로 모두 요청 원문에 이미지 1항목(b64 176,940자)이 있었고 모델이 신호를 정확히 답해 **성공**이다. B의 계획 호출에는 이미지가 없다(설계대로). 기록: `trajectories/W0/vision_check_20261130/`(커밋 제외).

후속 조치: 도구 결과 이미지는 쓰지 않고 시작 메시지 첨부 + JSON 텍스트 피드백으로 정했다(2026-11-22 사용자 결정, 7절). 따라서 smolagents 도구 이미지 경로와 agent-base 계획 모듈의 이미지 미수신은 구현에 영향이 없다. OpenHands에서 로컬 모델은 `capability_overrides`의 비전 설정을 켜야 한다.

확정 후 W1은 도구 구현, W2는 런타임·실행기, W3는 실험 집계에서 이 경계를 사용한다. 수정이 필요하면 의존 작업을 멈추고 W0에 사유·관측 출력·영향을 보고한 뒤 경계를 갱신한다. 출력 스키마 불일치를 임의 보정하거나 사용자 결정을 추측하지 않는다. 공유 docs 편집과 파일 소유권 이관은 W0 한 명이 맡는다.

기존 자체 루프(`agent.py`, `run_agent.py`, 기존 agent YAML)는 상태·복구 로직을 새 OCR-ACI로 옮긴 뒤 삭제했다(2026-11-21 사용자 결정, tasks 124). 삭제 시 CLI·실험 dispatch·YAML·테스트 참조를 함께 정리하며, 자체 루프 결과는 agent-base·OpenHands·smolagents 결과와 합치지 않는다.

현재 `experiment`의 완료 판정은 출력 `metrics.json`의 존재이며, 모델·조건·설정이 다른 실행의 재사용을 판별하지 않는다. W3 개편에서 공통 사진 목록과 식별자로 재개를 검증하고 실패 과제도 누락 채점·비용·제출 완료율에 남긴다. `metrics.py:1`의 B-MOD 평가 절차 준수 표현과 `evaluate.py:13`의 공식 제출 형식 표현은 정정 대상이다. 지표 계산은 contract C6, 파일 표현은 `filename transcription per line`으로 설명한다.
