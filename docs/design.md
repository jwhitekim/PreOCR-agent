# 공통 기술 설계 v0.2

상위 기준은 [contract.md](contract.md)이다. 이 문서는 구현 방식과 미정 사항을 관리한다. spec에는 관찰 가능한 요구사항만, 작업 상태에는 [tasks.md](tasks.md)를 사용한다.

## 0. 코드 구조

폴더 구조는 [SWE-agent](https://github.com/SWE-agent/SWE-agent)의 배치를 따른다. 에이전트가 행동하는 대상은 `environment/`, 에이전트가 쓰는 도구는 `tools/`, 실행과 채점은 `run/`에 둔다.

| 경로 | 내용 |
| --- | --- |
| `ocragent/environment/` | 평가 데이터(`bmod.py`)와 고정 OCR 엔진(`engines.py`) |
| `ocragent/tools/` | 필터 도구 모음과 계획 실행기(`filters.py`) |
| `ocragent/agent/` | 판단 신호(`signals.py`), VLM 백엔드(`models.py`), 에이전트 루프(`agent.py`) |
| `ocragent/baselines/` | 비교군: 무처리·고정 계획(`base.py`), 고정 파이프라인(`fixed.py`), Bui 등(`bui.py`), DocRes(`docres.py`), Oracle(`oracle.py`) |
| `ocragent/run/` | CLI(`evaluate.py`: prepare/run/score), 보정(`calibrate.py`), 에이전트 실행(`run_agent.py`), 비교군 보정·실행(`run_baseline.py`), 지표(`metrics.py`) |
| `config/` | 에이전트 설정(`agent/default.yaml`), 엔진별 판단 신호 설정(`judgment/<engine>.yaml`), 비교군 설정(`baselines/<method>_<engine>.yaml`) |
| `tests/` | 단위 테스트 |
| `trajectories/` | 실행 산출물. git에서 제외한다 |

진입점은 `python -m ocragent <prepare|run|score|calibrate|agent|baseline>`이다.

## 1. evaluation: 데이터와 지표

### B-MOD 단위와 분할

입력은 `b-mod_lines.zip`의 높이 48px 보정 줄 이미지이다. 현재 `bmod.prepare`는 9개 목록 파일을 모두 추출하고 지정 split의 줄 이미지만 추출한다. 이미 존재하는 이미지는 건너뛰며 반환값은 새로 추출한 이미지 수이다. 기본 추출 split은 valid이다.

`Line.photo_id`는 파일명의 `.jpg_rec_` 앞부분이다. `group_by_photo`는 이를 기준으로 줄을 묶는다. `select_lines`는 사진 ID를 정렬하고 seed로 섞어 사진 단위로 선택하므로, 선택 대상 난이도 안에서 한 사진의 줄이 표본 추출 때문에 일부만 잘리지 않는다. `--max-photos` 기본값은 제한 없음, seed 기본값은 0이다.

B-MOD valid는 테스트 전용이다. 원 논문의 페이지 템플릿 단위 8:1:1 분할을 유지한다. 합성 세트가 아직 없어 검증은 B-MOD train 일부에서 한다(3·5절). 합성 세트를 만들면 그 검증 분할도 함께 쓴다. 정답 사용과 분리 원칙은 [contract.md C4](contract.md#c4-정답-사용과-데이터-분리)를 인용한다.

### 합성 열화 세트

arXiv PDF에서 본문 줄 텍스트와 좌표를 추출하고, 렌더링 페이지에 Augraphy를 적용한다. 수식·표·캡션을 제외하며, 추출한 줄 좌표로 OCR 결과를 정답 줄에 대응시킨다. 논문 또는 페이지 원본 단위로 검증·테스트를 분리하고 같은 원본의 열화 변형도 함께 배정한다. 생성·로딩은 아직 구현 전이다. PDF 선정, 렌더링 해상도, 열화 종류·강도·개수, 줄 대응 알고리즘과 검증·테스트 규모는 미정, 구현 시 확정한다.

### OCR 어댑터

현재 `OcrResult`는 텍스트와 신뢰도 목록을 제공한다. 평균 신뢰도는 목록의 산술평균이며 목록이 비면 0.0이다. 이것만으로 두 엔진의 신뢰도가 같은 의미나 보정 수준을 갖는다고 가정하지 않는다.

| 엔진 | 현재 구현 |
| --- | --- |
| EasyOCR | `Reader(['en'], gpu=True, verbose=False)`가 기본. B-MOD 줄 전체를 하나의 수평 상자로 `recognize`에 전달하며 CRAFT 검출은 건너뛴다. 컬러 입력은 BGR에서 회색조로 변환한다. 반환 인식 항목의 텍스트를 공백으로 연결하고 항목별 신뢰도를 보존한다. |
| Tesseract | 언어 `eng`, `--psm 7`이 기본. `image_to_data`에서 비어 있지 않고 신뢰도가 음수가 아닌 단어만 취하며 신뢰도를 100으로 나눈다. |

제안서의 일반적인 EasyOCR 구성 설명과 달리, 현재 줄 이미지 평가는 검출기를 사용하지 않는다. EasyOCR 신뢰도 목록은 인식 항목 단위이며 Tesseract의 단어별 목록과 단위를 혼동하지 않는다. 합성 페이지에서 검출·줄 대응을 어떻게 연결할지는 미정, 구현 시 확정한다.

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

이 값은 B-MOD 48px 줄 이미지에 맞춘 1차 값이다. 조정이 필요하면 검증 분할에서만 하고, 합성 페이지에서는 크기 의존 값(배경 커널 등)을 다시 확인한다. 회색조 열기는 밝은 점을 지워 글자를 두껍게, 닫기는 어두운 점을 지워 획을 가늘게 만든다.

범위는 [contract.md C2](contract.md#c2-연구-범위)를 따른다. 휘어짐 펴기 등 기하 보정은 제외하고 기울기 보정은 후보에 둔다. B-MOD 줄 이미지는 이미 보정된 상태라 기울기 보정의 효과가 작을 수 있으며, 이는 실험에서 확인한다.

## 3. judgment-signals: 정답 없는 선택 기준

`ocragent/agent/signals.py`는 OCR 출력만 받는다. 정답·지표·데이터 모듈을 import하지 않으며, 테스트가 이를 확인한다.

- **사전:** 시스템 단어 목록 `/usr/share/dict/american-english`. 소문자로 바꾸고 `'s`를 떼어 쓴다. 파일 md5를 보정 결과에 기록한다.
- **토큰화:** 영문자 연속열을 소문자로 쓴다. 숫자와 문장부호는 무시하고, 한 글자 토큰은 `a`, `i`만 남긴다.
- **줄 신호:** 엔진 평균 신뢰도, 공백을 뺀 글자 수, 토큰 수, 사전 단어 수. 빈 출력은 모두 0이다.
- **사진 집계:** 신뢰도는 글자 수 가중 평균, 토큰·사전 단어 수는 합산한다. 사전 비율은 합산 사전 단어 / 합산 토큰이다.
- **결합 점수:** `w·신뢰도 + (1−w)·사전 비율`. 커버리지를 켜면 `min(1, 토큰 수 / 무처리 토큰 수)`를 곱해, 글자를 지워 소수의 확실한 단어만 남긴 상태가 이기지 못하게 한다. 빈 출력은 0점이다.
- **개선 판정:** 새 점수 > 현재 점수 + `min_gain`.

보정(`python -m ocragent calibrate`)은 **B-MOD train 일부**에서 한다. 합성 세트가 아직 없어서 이번에 정했으며, train은 valid와 페이지 템플릿 단위로 분리되어 있다. valid·test split을 주면 실행을 거부한다. 사진마다 고정된 후보 계획 13개(무처리 포함)로 OCR을 돌리고, 엔진별로 다음 순서로 고른다.

1. `w ∈ {0, .25, .5, .75, 1}` × 커버리지 on/off 중, 같은 사진 안 상태 쌍에서 점수 순서와 CER 순서가 일치하는 비율(CER 차 0.5%p 미만 쌍 제외)이 가장 높은 것. 동률이면 커버리지 on, w가 0.5에 가까운 쪽.
2. `min_gain ∈ {0, .005, .01, .02}` 중, "무처리 대비 개선" 판정의 균형 정확도가 가장 높은 것.

결과는 `config/judgment/<engine>.yaml`에 저장하고 테스트에서는 고정한다. train 사진 40장(seed 0)으로 고른 설정은 다음과 같다. 수치는 보정에 쓴 데이터에서 잰 값이다.

| 엔진 | w | 커버리지 | min_gain | 쌍별 일치율 (커버리지 없을 때 최고) |
| --- | --- | --- | --- | --- |
| EasyOCR | 0.5 | on | 0 | 0.838 (0.771) |
| Tesseract | 0.75 | on | 0 | 0.837 (0.669) | 경계는 [contract.md C4–C5](contract.md#c4-정답-사용과-데이터-분리)를 따른다.

## 4. vlm-agent: 상태 전이와 복구

Gemini(google-genai SDK)를 temperature 0, JSON 응답 모드로 호출한다. 기본 모델 ID는 `config/agent/default.yaml`의 `gemini-2.5-flash`이며 `--model`로 바꿀 수 있다. 이 ID는 아직 실제 호출로 확인하지 않았다(API 키 미설정). trajectory마다 모델 ID와 실행 시각을 기록한다. 테스트와 재현에는 응답을 미리 정해 둔 `ScriptedModel`을 쓴다.

에이전트(`PreprocessAgent.run(photo_id, images)`)는 줄 이미지만 받는다. 정답은 사진 처리가 끝난 뒤 실행기(`run_agent.py`)가 채점할 때만 붙인다.

- **입력 제시:** 사진의 줄 중 최대 6개를 고르게 골라 세로로 이어 붙인 PNG 한 장, 그 줄들의 OCR 텍스트와 신뢰도, 도구 목록(단계별 실제 값 포함)을 준다. `include_ocr: false`면 OCR 텍스트와 신뢰도를 숨긴다(이미지 전용 ablation).
- **계획:** VLM은 원본에 적용할 전체 계획(최대 3단계)을 JSON으로 낸다. 단계를 누적하지 않고 계획 단위로 비교·복구한다. 형식 오류나 3단계 초과는 OCR 없이 오류 안내 후 다시 묻고, 2회를 넘으면 종료한다.
- **실행·반성:** 계획을 사진의 모든 줄에 같은 순서로 적용하고 줄마다 OCR을 돌린다(계획 평가 1회 = 줄 수만큼의 OCR 호출). `signals.improved`가 참일 때만 현재 상태를 바꾸고, 아니면 이전 상태(계획·줄별 OCR 결과·신호·점수)를 유지한다. VLM의 설명은 판정에 쓰지 않는다.
- **재스케줄링:** 현재 최고 상태의 OCR 출력과 시도 이력(계획, 점수, 유지/복구)을 보여 주고 다음 계획이나 `{"stop": true}`를 받는다. 이미 시도한 계획은 OCR 없이 무개선으로 센다.
- **종료:** 계획 평가 6회(무처리 포함), 연속 무개선 2회, VLM 중단 응답, 형식 오류 한도 중 먼저 걸리는 것. 개선 시에만 상태를 바꾸므로 현재 상태가 곧 최고 점수 상태이며, 동점은 먼저 도달한 상태를 유지한다.
- **비용 기록:** 사진별 계획 평가 수, OCR 호출 수, VLM 호출 수, 시간을 trajectory와 `metrics.json`에 남긴다.

예산과 patience는 1차 값이며 조정은 검증 분할에서만 한다. 프롬프트 문안도 같은 설정 파일에 있다.

## 5. baselines: 공통 OCR과 비교 범위

baselines의 직접 의존은 evaluation과 filter-tools뿐이다. 에이전트나 판단 신호의 완성을 구현 전제로 요구하지 않는다. 공통 OCR 설정은 [contract.md C3](contract.md#c3-공정한-비교)를 따른다.

비교군은 사진의 줄 이미지만 받아 전처리된 이미지를 돌려준다. 실행기(`python -m ocragent baseline run`)가 모든 방법의 출력에 같은 엔진 인스턴스로 OCR을 돌리고, 엔진 설정을 `metrics.json`의 `engine_settings`에 남긴다. `run`, `agent` 실행기도 같은 항목을 기록한다. 설정 선택(`baseline fit`)은 B-MOD train 일부에서만 하며 valid·test를 주면 거부한다.

| 비교군 | 적용 방식 |
| --- | --- |
| 무처리 | 읽은 이미지를 그대로 OCR에 넣는다(`run`에 `--plan`이 없을 때와 같은 입력). |
| 고정 파이프라인 | Tesseract 문서의 크기 조정 → 이진화(Otsu·적응형) → 노이즈 제거(미디언) → 팽창/침식(회색조 열기·닫기) → 기울기 보정 5단계를 모든 줄에 같게 적용한다. 단계 순서는 고정하고 단계별 변형·수준만 좌표 하강(최대 2회 반복)으로 검증 코퍼스 CER이 가장 낮게 고른다. 시작점은 `resize:2, otsu:2, median:1, morph_open:1, deskew:1`이다. |
| Bui 등 | 후보는 무처리와 도구별 단계 2(총 14개)이다. 검증 사진마다 후보별 CER을 구해 가장 낮은 후보를 라벨로 삼고(동률은 목록 앞쪽), 작은 CNN(합성곱 4블록, 입력 32×384 회색조)을 줄 단위로 학습한다. 사진 단위로 줄별 확률을 평균해 하나를 고르며, 15 epoch, Adam 1e-3, 클래스 빈도 역가중을 쓴다. 가중치는 설정 옆 `config/baselines/bui_<engine>.pt`에 둔다. |
| DocRes | 공개 코드(github.com/ZZZHANG-jx/DocRes, MIT, 커밋 `d3e3a18`)를 `.tools/DocRes`에, 가중치 `docres.pkl`(183MB)을 저자 HF Space `qubvel-hf/documents-restoration`에서 받는다. 범위 안 작업 deshadowing·appearance·deblurring 중 검증 CER로 하나를 고른다. dewarping·end2end는 MBD 경계 모델이 필요한 기하 보정이라 제외한다. 원본 `inference.py`는 MBD를 import하므로 쓰지 않고, 같은 프롬프트·추론 절차를 배열 입력으로 다시 썼다. 원본 `utils.py`는 NumPy 1.24에서 없어진 `np.bool`을 써서 import되지 않으므로, 거기서 쓰던 `convert_state_dict`와 `stride_integral`도 같은 동작으로 옮겼다. 외부 코드에서는 모델 정의만 import한다. 페이지로 학습된 모델이라 사진의 줄들을 세로로 쌓아 한 번에 복원한 뒤 줄로 다시 자른다. 줄 사이 간격과 여백은 각 줄의 테두리 색으로 채운다(흰색으로 채우면 배경 추정이 틀어져 appearance 결과가 어두워졌다). 가중치는 `weights_only=True`로 읽는다. |
| Oracle | 탐색 범위는 무처리와 모든 도구·단계의 단일 적용(40개)이다. 정답으로 사진별 CER이 가장 낮은 후보를 고르고 동률은 목록 앞쪽을 택한다. `uses_ground_truth: true`로 표시하며, 테스트 일부(`--max-photos`)에서 그 범위 안의 상한으로만 보고한다. |

2026-10-30 기준 보정 결과(B-MOD train, seed 0, 보정에 쓴 데이터에서 잰 CER):

| 비교군 | EasyOCR | Tesseract |
| --- | --- | --- |
| 고정 파이프라인 (20장) | `resize:1,adaptive:1,median:1,morph_open:1,deskew:1`, CER 45.5% (무처리 35.9%) | `resize:2,otsu:2,median:1,morph_close:1,deskew:2`, CER 47.0% (무처리 43.0%) |
| Bui 등 (120장) | 학습 데이터 사진 단위 정확도 0.683 | 미실행(CPU에서 수 시간 소요) |
| DocRes (20장) | deblurring, CER 25.5% (무처리 35.9%) | deblurring, CER 37.5% (무처리 43.0%) |

Oracle 정답과 결과는 일반 추론의 계획·선택에 공급하지 않는다. 학습 기반 비교군이 사용하는 코드나 모델의 범위가 이번 연구 범위와 맞는지는 적용 전에 확인한다.

## 6. experiments: 질문별 분석과 비용

RQ1은 데이터 세트·OCR 엔진·B-MOD 난이도별로 제안 시스템과 기준선의 CER/WER을 비교한다. RQ2는 판단 신호와 실제 오류율의 관계, 열화별·엔진별 한계를 분석한다. 신호 선택은 검증에서 끝내고 테스트에서는 고정한 방식의 유효성을 평가한다.

필수 ablation은 반성 없이 한 번만 결정하는 경우와 OCR 결과 없이 이미지만 사용하는 경우이다. 오픈 VLM 교체는 선택 실험으로 남긴다. 선택 실험을 수행하지 않은 것을 필수 작업의 미완료로 보지 않는다.

이미지당 OCR·VLM 호출 수와 처리 시간을 보고하고, B-MOD는 사진 그룹당 결정 비용과 줄 단위 OCR 비용의 관계를 명시한다. 무처리보다 악화된 사례를 엔진별로 분석하고, 작은 예비 표본과 본 실험을 구분한다.

실험은 `python -m ocragent experiment <run|report|failures|rq2>`로 한다. `config/` 아래 설정은 모두 검증 데이터로 고정한 뒤 읽기만 하며, 이 명령은 `config/`에 쓰지 않는다.

- **실험 목록:** `config/experiments/main.yaml`. 테스트 split(B-MOD valid) 전체 1,888장에서 엔진 2개 × 방법(무처리, 고정 파이프라인, Bui, DocRes, 에이전트, ablation 2개)을 돌린다. Oracle은 사진당 OCR이 40배라 테스트 앞쪽 100장(seed 0 표본)에서만 돌린다. `run`은 끝난 실행을 건너뛰고, 실패한 실행(API 키 없음, 설정 없음 등)은 사유와 함께 남긴 채 다음으로 넘어간다.
- **RQ1·비용(`report`):** 실행별 `metrics.json`을 모아 `report.md`와 `results.csv`를 만든다. 표는 방법, ablation, 상한(정답 사용)으로 나누고, 난이도별 CER과 전체 WER, 사진당 OCR·VLM 호출 수와 초를 적는다. 시간은 실행기 안에서 사진 처리 시작부터 끝까지이며 모델 로딩은 뺀다. 테스트 split보다 적은 사진으로 돈 실행은 `(subset)`으로 표시하고, 같은 엔진 안에서 OCR 설정이 다르면 경고한다.
- **ablation:** `config/agent/no_reflection.yaml`(첫 유효 계획을 신호 확인 없이 채택하고 종료)과 `config/agent/image_only.yaml`(VLM에 OCR 텍스트·신뢰도를 보이지 않음). 나머지 설정은 기본값과 같다.
- **RQ2(`rq2`):** 테스트 사진 일부(기본 100장)에서 보정 때와 같은 후보 계획 13개로 OCR을 돌리고, 고정된 `config/judgment/<engine>.yaml`로 상태 쌍 일치율, 무처리 대비 개선 판정 균형 정확도, 사진 안 점수–CER 순위 상관(Spearman), 점수 기반 선택 CER을 잰다. B-MOD에는 열화 유형 라벨이 없어 사진의 다수 난이도(easy/medium/hard)로 나눠 본다.
- **실패 분석(`failures`):** 각 방법의 `lines.jsonl`을 무처리 실행과 사진 단위로 비교해, CER이 늘어난 사진을 `failures.csv`(차이 순)로 남기고 난이도별·선택 계획별 개수를 요약한다.
