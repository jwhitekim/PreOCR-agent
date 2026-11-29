# 전체 구현 체크리스트 v0.5

기준일은 2026-11-20이며 2026-11-23 결정·W0 결과까지 반영했다. `[x]`는 각 항목에 적힌 방식(코드 확인, 단위 테스트, 예비 실행)으로 확인한 항목이다. 평가 기반 기능의 완료와 전체 비교 실험의 완료는 구분한다.

작업 순서는 evaluation → filter-tools → judgment-signals → ocr-aci → baselines → experiments → deliverables이다. baselines의 직접 의존은 evaluation·filter-tools이며, experiments는 앞선 다섯 capability에, deliverables는 experiments에 의존한다. 미정 값은 구현 또는 작성 시 확정해 design에 기록한다. 기존 `[x]`는 기존 경로에서 확인한 범위이며 새 OpenHands·smolagents 통합의 완료를 뜻하지 않는다.

## 병렬 작업 계획

W0가 먼저 선행 검증·관련 사용자 결정·공통 API를 정리한다. 이후 W1·W2·W3를 서로 다른 파일에서 동시에 진행할 수 있다. W4는 선택 엔진(EasyOCR)과 검증 설정이 준비되면 독립 진행하며 W5는 합성 세트 제외 결정(2026-11-21)에 따라 착수하지 않는다. W6의 관련 연구 조사는 바로 시작할 수 있고, 2·3절은 파일럿 후, 4절·서론·결론과 최종 발표는 실험 결과 후에 완성한다. 결정이나 기술 전제에 의존하지 않는 읽기·점검은 먼저 할 수 있다.

### 작업 묶음과 파일 소유권

목표 경로와 새 테스트 파일명은 design 9절 「경로와 소유」에 확정했다(2026-11-23). 목표 디렉터리는 아직 없다. 아래 경계 밖의 수정은 소유권 이관 후 수행하며 같은 파일을 동시에 수정하지 않는다. 모든 묶음의 docs 변경은 W0가 취합한다.

| 묶음 | 담당 파일·디렉터리 경계 | 선행 조건 | 산출물·완료 판정 |
| --- | --- | --- | --- |
| W0 선행 검증·결정·통합 | docs 전체의 단일 작성자, 선행 검증 기록. 구현 파일은 이관 없이 수정하지 않음 | 상위 계약·현황 읽기, 사용자 선택 수집 | design 7절 결정 기록·9절 확정 API, 실제 비전 전달 근거, 파일 소유권과 검증 명령 인계 |
| W1 OCR-ACI 도구 | 목표 `preocragent/aci/`·`config/aci/default.yaml`·`tests/test_aci.py`, 기존 `preocragent/tools/filters.py`·`preocragent/agent/signals.py`·`preocragent/run/calibrate.py`·`config/judgment/`, `tests/test_filters.py`·`tests/test_signals.py`·`tests/test_aci_portability.py`와 배정된 새 도구 테스트(`agent.py`·`config/agent/`·`tests/test_agent.py`는 124에서 삭제) | W0 비전 전달 통과·API 확정. 기존 경로 정리는 상태·복구 이관 검증 후 | agent-base·OpenHands·smolagents 공용 도구 패키지, 상태·복구·종료·사진별 동일 계획과 피드백·가드레일·파라미터 단계·이력 요약의 on/off 구현(네 ablation 실행은 방식 토론 뒤 별도 단계), 도구 단위 검증과 인계 기록 |
| W2 런타임·실행기 | 목표 `preocragent/runners/`·`config/runners/`·`config/aci/instructions_v<N>.md`·`tests/test_runners.py`, `preocragent/agent/models.py`·`preocragent/run/run_agent.py`·`pyproject.toml`, 배정된 새 런타임 테스트 | W0 비전 전달·제출 API·ACI 없는 조건에 기존 필터 코드 미제공(확정). W1과는 확정 API로 병렬 개발 | agent-base·OpenHands·smolagents ± OCR-ACI 실행기·이미지/지침 전달·정답 격리·제출 수집, 한도 초과·공통 OCR 통합 점검 |
| W3 실험·평가 도구 | `preocragent/run/experiment.py`·`preocragent/run/metrics.py`·`preocragent/run/evaluate.py`·`preocragent/environment/`, `config/experiments/`, `tests/test_experiment.py`·`tests/test_metrics.py` | 설정·기록 API 후 구조·시험 작성. 본 실행은 W1·W2 통합·사용자 선택·검증 고정 후 | 공통 200장 ID·실행 행렬, 식별자별 기록, report·failures·rq2·paired 검정과 통합 결과 |
| W4 비교군 보완 | `preocragent/baselines/`(AgenticIR 재구현 파일 경로는 미정, 구현 시 확정), `preocragent/run/run_baseline.py`, `config/baselines/`, `tests/test_baselines.py` | 선택 엔진과 train 검증 입력. W1 공통 도구는 읽기만 | Tesseract Bui 학습 제외 기록, DocRes 실제 추론, AgenticIR 재구현·train 점검, 같은 OCR 설정 확인 |
| ~~W5 합성 세트~~ (제외: 2026-11-21 사용자 결정) | 새 합성 생성·로딩 모듈·설정·테스트만 배정. 기존 bmod·엔진·지표 수정은 W3와 소유권 이관 후 | 합성 포함 결정·원본 분리·평가 API | 원본별 분할·열화·줄 대응·동일 지표 검증. 실제 산출물·명령은 배정 시 확정 |
| W6 논문·발표 | 사용자 결정 후 배정한 원고·그림·pptx 경로와 그 경로를 커밋에서 빼는 `.git/info/exclude` 항목. docs 수정은 W0에 인계 | 파일럿·원칙 후 초안, 본 실험 후 결과·한계, 발표 템플릿 수령 후 발표 최종본 | deliverables 요구사항과 수치 대조, 확정 경로의 논문·발표 인계 |

### 검증 명령과 기록

경로는 저장소 루트 기준이다. 현재 `.venv/bin/python -m pytest --version`은 pytest 8.3.4이며, `.venv/bin/python -m pytest tests/ -q`로 아래 여섯 파일의 99개 테스트가 모두 통과했다(2026-11-20). 새 ACI·런타임 테스트는 아직 없으며 생성 후 W0가 실제 명령을 추가한다. 합성 세트는 만들지 않으므로 합성 테스트도 없다(2026-11-21 사용자 결정).

| 범위 | 현재 실행 가능한 단위 테스트 명령 |
| --- | --- |
| W1 OCR-ACI·도구·신호 | `.venv/bin/python -m pytest tests/test_aci.py tests/test_aci_portability.py tests/test_filters.py tests/test_signals.py -q` |
| W3 실험·지표 | `.venv/bin/python -m pytest tests/test_experiment.py tests/test_metrics.py -q` |
| W4 비교군 | `.venv/bin/python -m pytest tests/test_baselines.py -q` |
| 전체 회귀 | `.venv/bin/python -m pytest tests/ -q` |

기존 테스트만으로 OpenHands·smolagents·실제 비전·DocRes 및 AgenticIR 추론을 검증했다고 하지 않는다. W2는 실제 이미지 전달·정답 접근 차단·제출·미제출/한도 초과를 점검하고 W3는 실패 포함 지표·재개·paired 집계를 확인한다. DocRes의 최소 경로 점검 예시는 `.venv/bin/python -m preocragent baseline run --method docres --split train --engine easyocr --max-photos 1 --seed 0 --out trajectories/W4/docres_smoke_easyocr`이다. 선택한 엔진별로 수행하며 1장 점검을 본 실험이나 보정 규모로 사용하지 않는다.

실행 기록은 후보 `trajectories/<W번호>/` 아래에 명령·설정·입력 ID·성공/실패·산출물 경로를 남기고 W0에 인계한다. W3 결과 경로는 조건·모델·엔진·반복별로 분리한다. W1~W4의 실제 경로는 design 9절에 확정했다(2026-11-23). W6의 경로는 작성 시 확정한다. 완료는 해당 단위 검증·실제 실행 검증·산출물 존재와 요구사항 충족을 함께 확인한다. 형식 검사는 `bash ~/.claude/plugins/marketplaces/jwhitekim-tools/skills/spec-docs/scripts/check-spec.sh docs/`로 수행한다.

### 선행 검증·결정 체크리스트

아래는 `W3:`처럼 담당을 따로 적은 항목을 빼고 W0 담당이다. 미결정·미검증 항목과 연결된 작업은 보류한다. 예상과 다른 출력이나 결정 충돌은 해당 의존 작업을 멈추고 근거·영향을 보고하며, 해결 후 공통 기록을 갱신해 재개한다.

- [x] 여러 LLM 목록을 사용자에게 확인하고 모델 ID와 결정 날짜를 design 7절에 기록한다. (근거: ExperimentMultipleLlms)
- [x] W3: train 파일럿에서 로컬 주 모델(qwen3.8:27b·qwen3.6:35b-a3b)의 도구 호출 성공률·시간을 비교해 주 모델과 thinking 설정을 정하고 design 7절에 기록한다. (근거: ExperimentMultipleLlms) — 파일럿 2026-11-26, qwen3.8:27b·thinking 끔 확정 2026-11-30
- [x] OpenHands·smolagents 외 추가 범용 에이전트를 넣지 않는다는 사용자 결정(2026-11-21)을 기록하고 비교 대상을 두 개로 확정한다. (근거: ExperimentAgentComparison)
- [x] 주 비교표의 EasyOCR 확정과 Tesseract 실험 범위 제외(2026-11-21 사용자 결정)를 기록하고 기존 Tesseract 결과는 기록으로만 남긴다. (근거: ExperimentEngineScope)
- [x] 합성 세트를 만들지 않는다는 사용자 결정(2026-11-21, API 비용)을 기록하고 W5와 RQ1 합성 세트 보고를 제외로 정리한다. (근거: EvaluationSyntheticScope)
- [x] ACI 없는 범용 에이전트에 기존 필터 모음 코드를 제공하지 않기로 한 사용자 결정(2026-11-21)을 기록한다. (근거: AciOpenHandsSpecialization)
- [x] AgenticIR 원 논문 모델을 사용할 수 없어 대체가 필요하면 사용자에게 결정받고 모델·설정 변경을 기록한다. (근거: BaselineAgenticIr) — qwen3.8:27b 대체 실행, 2026-11-30 사용자 결정
- [x] 라이선스 표기가 없는 AgenticIR 공개 코드를 쓰지 않고 논문 설명에 따라 직접 재구현하기로 한 사용자 결정(2026-11-22)을 기록한다. (근거: BaselineAgenticIr)
- [x] 최종 보고를 2026-12-03 23:59까지 제출하는 CVPR 논문 형식 보고서로 확정하고 산출물 범위를 기록한다(2026-11-21 사용자 결정). (근거: DeliverablePaperStructure)
- [x] 발표·최종 보고 일정 기준의 작업 우선순위와 축소 후보를 확정하고 기록한다(2026-11-22 사용자 결정: 핵심은 agent-base ± OCR-ACI 짝 비교와 RQ2, 일반화 확인·추가 모델·AgenticIR 재구현은 축소 후보). (근거: ExperimentSchedulePriority)
- [x] 축소를 결정하면 바뀌는 요구사항과 충족하지 못한 범위를 proposal·spec·tasks에 기록하고 실행 행렬을 갱신한다. 2026-11-26 결정(design 7절 「실험 축소」)은 proposal·spec·design에 기록했고, 실행 행렬은 W3가 갱신했다(50180a1). (근거: ExperimentSchedulePriority)
- [x] W3가 인계한 본 실험 비용 추정을 사용자에게 보고하고 승인 여부를 기록한다. (근거: ExperimentBudgetEstimate) — 승인 2026-11-30(design 7절)
- [ ] ablation 단계에서 W3가 따로 추정한 ablation 비용을 사용자에게 보고하고 승인 여부를 기록한 뒤 ablation을 실행한다. (근거: ExperimentBudgetEstimate)
- [x] 자체 루프(agent.py·run_agent.py·기존 agent YAML)를 삭제하기로 한 사용자 결정(2026-11-21)을 기록하고 W1·W2·W3의 이행 경계를 기록한다. (근거: AciLegacyMigration)
- [x] 투고처를 정하지 않고 최종 보고의 CVPR 형식으로 대체한다는 사용자 결정(2026-11-21)을 기록하고 원고 형식의 적용 기준으로 삼는다. (근거: DeliverablePaperStructure)
- [ ] 발표 템플릿을 사용자에게 받아 적용한다. 발표 2026-12-01·19장 이내는 사용자 결정(2026-11-21)으로 기록했다. (근거: DeliverablePresentationDeck)
- [x] 논문·발표 파일을 저장소 안에 두고 .git/info/exclude로 커밋에서 제외하기로 한 사용자 결정(2026-11-21)을 기록한다. 실제 경로와 제외 항목은 W6이 작성 시 확정한다. (근거: DeliverableArtifactLocation)
- [x] OpenHands SDK의 이미지가 실제 모델 요청에 포함되는지 train 몽타주로 검증하고 버전·설정·성공 또는 실패 근거를 기록한다. (근거: AciVisionDeliveryValidation)
- [x] smolagents 버전·images 인자 타입별 실제 이미지 전달을 train 몽타주로 검증하고 근거를 기록한다. (근거: AciVisionDeliveryValidation)
- [x] 사용자 선택 모델(로컬 후보 2개·게이트웨이 모델 2개)마다 agent-base·OpenHands·smolagents 세 프레임워크의 비전 전달·응답을 검증하고 실패 시 모델을 임의 교체하지 않고 보고한다. (근거: AciVisionDeliveryValidation)
- [x] 도구 API·사진/줄 ID·제출·실행 기록·실제 경로를 design 9절에 확정한 뒤 W1·W2·W3에 인계한다(2026-11-23). (근거: AciInterfaceAgreement)
- [x] 기존 전체 단위 테스트를 실제 실행하고 기준 결과와 미검증 범위를 기록한다(2026-11-20, 99개 통과). (근거: ExperimentIntegrationVerification)
- [ ] 묶음별 실제 담당 파일·출력 경로·새 테스트 명령·완료 조건을 배정하고 충돌 시 정지·인계·재개 기록을 관리한다. (근거: ExperimentWorkstreamHandoff)

## 1. evaluation

- [x] 모든 목록과 요청 split의 이미지를 추출하고 기존 이미지를 건너뛰는 B-MOD 준비 경로를 구현·코드 확인한다. (근거: EvaluationBmodPreparation)
- [x] 파일명·전사 파싱, 무정답 None 처리와 사진 그룹화를 구현하고 기존 파싱·그룹화 테스트를 확인한다. (근거: EvaluationBmodRecords)
- [x] seed에 따른 사진 단위 부분집합 선택과 제한 없는 전체 선택을 구현·코드 확인한다. (근거: EvaluationPhotoSampling)
- [x] 공백만 정규화하고 대소문자·문장부호를 유지하는 동작을 구현·테스트한다. (근거: EvaluationTextNormalization)
- [x] 문자·단어 Levenshtein, 대체 구현과 전체 정답 수 기반 난이도별·전체 집계를 구현하고 기존 지표 테스트를 확인한다. (근거: EvaluationCorpusMetrics)
- [x] 예측 누락을 삭제 오류로 반영하고 빈 출력과 누락 수를 구분하는 동작을 구현·코드 및 기존 누락 테스트로 확인한다. (근거: EvaluationMissingPredictions)
- [x] 검출 없는 영어 줄 전체 EasyOCR 어댑터를 구현하고 예비 실행(줄 255개)과 코드로 확인한다. (근거: EvaluationEasyOcrAdapter)
- [x] 단일 줄 Tesseract 어댑터와 실행 파일 선택을 구현하고 예비 실행(줄 255개)과 코드로 확인한다. (근거: EvaluationTesseractAdapter)
- [x] 공통 OCR 결과의 신뢰도 목록과 빈 목록 평균 처리를 구현·코드 확인한다. (근거: EvaluationConfidenceOutput)
- [x] none 실행, 무정답 실행 차단, 이미지 누락 처리와 세 가지 평가 산출물 저장 경로를 구현·코드 확인한다. (근거: EvaluationRunArtifacts)
- [x] 기존 예측 전체·부분 재채점 및 선택적 JSON 저장 경로를 구현·코드 확인한다. (근거: EvaluationPredictionScoring)
- [ ] ~~W5: 합성 세트 포함 결정 후 arXiv 본문 줄 추출·Augraphy 합성·로딩·원본 단위 분리·OCR 줄 대응을 구현하고 같은 지표로 평가되는지 검증한다.~~ (제외: 2026-11-21 사용자 결정) (근거: EvaluationSyntheticDataset)

- [x] W3: metrics.py의 B-MOD 평가 절차 준수 docstring을 지표 참고와 contract C6의 자체 정의로 정정한다. (근거: EvaluationCorpusMetrics)
- [x] W3: evaluate.py의 공식 제출 형식 표현을 filename transcription per line으로 정정한다. (근거: EvaluationRunArtifacts)
- [x] W3: 평가·지표 회귀 테스트를 실행·보완하고 공통 100장/200장 포함·사진 단위 선택과 누락 채점을 확인한다. (근거: EvaluationPhotoSampling)

## 2. filter-tools

- [x] 약 10종의 최종 도구 목록(기울기 보정 포함, 휘어짐 펴기 등 기하 보정 제외)을 확정하고 구현·확인한다. (근거: FilterSpatialCatalog)
- [x] 필터별 3단계 파라미터 수치를 확정하고 선택 단계와 실제 값을 확인할 수 있게 구현한다. (근거: FilterParameterLevels)
- [x] 순차 실행·적용 이력과 에이전트 계획의 3단계 초과 차단(고정 기준선은 제외)을 구현·확인한다. (근거: FilterCompositionLimit)

## 3. judgment-signals

- [x] 사전·토큰화·엔진 신뢰도 집계·빈 출력 처리를 확정하고 두 신호 및 결합 점수를 구현한다. (근거: JudgmentSignalInputs)
- [x] 검증셋에서 실제 CER과의 일치도 기준·결합 방식·개선 판정 기준을 확정하고 테스트 전에 고정한다. (근거: JudgmentCalibration)
- [x] 추론 점수 계산에 정답·실제 오류율·Oracle 결과가 유입되지 않는지 확인한다. (근거: JudgmentGroundTruthIsolation)

- [x] W1: 선택 엔진의 판단 신호·필터 설정을 train 검증 파일럿에서 확인·필요 시 재보정하고 테스트 전에 고정 기록한다. (근거: JudgmentCalibration)

## 4. ocr-aci

기존 자체 루프로 구현했던 상태 전이·복구·종료·사진별 계획은 새 OCR-ACI의 완료로 치지 않는다. 아래는 모두 구현 전이다.

- [x] W2: W0에서 검증한 openhands-sdk 1.63.1을 그대로 쓰고(바꾸면 W0 재검증) 최대 턴·시간 제한을 검증으로 확정하며, OpenHands 짝 행의 같은 LLM·CodeActAgent·temperature 0·웹 및 MCP 끔·같은 과제문과 + OCR-ACI 전용 패키지·지침·이미지 구분을 구현·검증한다. (근거: AciOpenHandsSpecialization)
- [x] W1: OCR-ACI 도구 패키지·지침을 agent-base·OpenHands·smolagents에서 공용화하고 같은 입력에 도구 동작·판단 규칙이 같은지 확인한다. (근거: AciFrameworkPortability)
- [x] W2: ACI 없는 행이 쓰는 OpenCV·EasyOCR을 세 프레임워크 환경(`.venv`, `.tools/venvs/oh`, `.tools/venvs/smol`)에 설치하고, design 9절 「격리 실행」의 연결 목록대로 샌드박스 안에서 OCR(GPU)과 프레임워크가 실행되며 저장소·`data/`가 보이지 않는지 시험한다. (근거: AciGroundTruthIsolation)
- [x] W2: W0에서 검증한 smolagents 1.26.0을 그대로 쓰고(바꾸면 W0 재검증) 코드 실행기 종류·최대 스텝을 검증으로 고정하고 9절 「격리 실행」을 적용하며 ± OCR-ACI 실행기를 같은 LLM·temperature 0·최대 턴·웹 및 MCP 끔·과제문으로 구성하며 ACI 없는 환경의 코드·지침 격리를 확인한다. (근거: AciFrameworkPortability)
- [x] W2: W0에서 확인한 smolagents `run(..., images=[PIL])` 시작 이미지 전달을 실행기에 적용하고 지침 전달 방식을 확정해 OpenHands와의 차이를 기록하며 공용 도구 패키지 연결을 검증한다. (근거: AciFrameworkPortability)
- [x] W2: 공통 과제문과 OCR-ACI 지침 초안을 쓰고 train 파일럿으로 고친 뒤 짝 조건의 과제문 동일·지침 분리와 문안 버전을 기록해 고정한다. (근거: AciTaskPromptAuthoring)
- [x] W1: 현재 OCR 텍스트·신뢰도·허용 도구 목록을 JSON 텍스트로 반환하는 사진 보기 도구를 구현·검증한다(이미지 없음). (근거: AciPhotoObservation)
- [x] W2: 세 실행기가 과제 시작 메시지에 원본 줄 몽타주를 한 번 첨부하도록 구현·검증한다. (근거: AciPhotoObservation)
- [x] W1: 계획 전체 검증과 전처리·공통 OCR·판단 점수·유지/복구 피드백을 구현하고 잘못된 도구·수준·길이·형식은 OCR 없이 거부하는지 확인한다. (근거: AciPlanAction)
- [x] W1: 계획 시도 안의 유지·복구 가드레일로 판단 신호 개선 시만 상태를 유지하고 계획·이미지·OCR·점수의 대응을 복구하며 VLM 설명으로 판정을 바꾸지 않는지 확인한다. (근거: AciSignalRollback)
- [x] W1: 최고 상태·시도 요약 조회와 이미 시도한 계획의 OCR 없는 무개선 처리를 구현·검증한다. (근거: AciHistorySummary)
- [x] W1: 검증에서 고정한 평가 예산·정체·오류 한도 및 제출에 따른 최고 상태 확정과 동점 규칙을 계획 시도 안의 탐색 종료 가드레일로 구현하고, 종료 후 계획 시도가 OCR 없이 거부되는지 검증한다. 턴·시간 한도는 W2 실행기가 맡는다. (근거: AciTermination)
- [x] W1: 사진 1장당 에이전트 과제 1개로 실행하고 같은 사진의 모든 대상 줄에 같은 전처리 계획을 적용하는지 확인한다. (근거: AciPhotoPolicy)
- [x] W2: agent-base·OpenHands·smolagents의 ACI 없는 조건과 + OCR-ACI 실행 환경에 해당 사진의 줄 이미지만 제공하고 정답·전사 목록·다른 사진·보정 결과·trajectories 접근을 격리·확인한다. (근거: AciGroundTruthIsolation)
- [x] W2: 전처리 결과 제출 형식을 확정하고 텍스트 직접 제출 차단·공통 OCR 채점·미제출 및 시간/턴 초과의 누락 채점·제출 완료율 보고를 구현·검증한다. (근거: AciSubmissionScoring)
- [x] W2: 사진별 모델 ID·실험 날짜·에이전트 프레임워크와 버전·조건·설정·종료 상태·턴·캐시 포함 프롬프트 토큰·시간·OCR 및 VLM 호출 수를 실패 과제까지 기록한다. (근거: AciRunRecord)

- [x] W1: 기본 구성 구현 때 피드백·가드레일·파라미터 단계·이력 요약을 설정으로 켜고 끌 수 있게 만들어 둔다. 기본 구성의 완료 조건에 포함한다. (근거: AciComponentToggles)
- [ ] W1(ablation 단계, 방식 토론 뒤): agent-base 에이전트 + OCR-ACI 대상 네 ACI ablation을 구현·검증하고 자유 파라미터·검사 완화 세부를 train 검증에서 고정한 뒤 제거 요소 외 동작이 동일한지 확인·인계한다. 기본 구성의 완료 조건이 아니다. (근거: ExperimentAblations)
- [x] W1: 상태·rollback 이관을 검증한 뒤 agent.py·기존 agent YAML·자체 루프 테스트를 삭제하고 참조를 정리한다. (근거: AciLegacyMigration)
- [x] W2: run_agent.py를 삭제하고 모델 백엔드를 이행하며 W3에 CLI·dispatch 연결용 실행 API를 인계한다. (근거: AciLegacyMigration) — run_agent.py 삭제 8209da3. 모델 호출은 세 프레임워크 실행기가 직접 하며 `preocragent/agent/models.py`를 참조하는 코드는 없다. W3는 `runners.run`의 `run_photo`·`regrade_photo`·`cell_config_hash`를 `experiment.resolve_runners`로 연결했다(2026-11-29 확인).

- [x] W2: 확정한 OpenHands 의존성·설치/마운트 방식과 새 패키지 탐색을 정리하고 + OCR-ACI 조건에서 도구를 import할 수 있으며 ACI 없는 조건에는 없는지 확인한다. (근거: AciOpenHandsSpecialization)
- [x] W2: agent-base를 패키지 의존성으로 설치해 제안 에이전트와 agent-base 에이전트의 ACI 없는 조건·+ OCR-ACI 조건을 구성하고, 같은 LLM·최대 턴·과제문에서 OCR-ACI 패키지만 다르며 agent-base 코드를 복사하지 않았는지 확인한다. (근거: AgentBasePackageDependency)

## 5. baselines

- [x] 기존 none 경로를 전체 공통 비교 절차의 무처리 기준선으로 편입·검증한다. (근거: BaselineUnprocessed)
- [x] 5단계 고정 파이프라인의 파라미터를 train 일부의 코퍼스 CER로 확정하고 모든 이미지에 동일 적용한다. (근거: BaselineFixedPipeline)
- [x] EasyOCR 범위에서 Bui 등의 CNN 단일 필터 선택을 재구현하고 YAML·가중치 및 공통 OCR 평가 연결을 확인한다. (근거: BaselineBuiSelection)
- [x] DocRes 코드·가중치·적용 범위를 확정하고 공통 OCR 평가에 연결한다. (근거: BaselineDocResRestoration)
- [x] Oracle 부분집합·후보 범위·최상 선택 기준을 확정하고 정답 사용을 Oracle 평가에 격리한다. (근거: BaselineOracleBound)
- [x] 엔진별 모든 비교군의 OCR 설정과 평가 대상이 같은지 확인한다. (근거: BaselineOcrParity)

- [ ] ~~W4: Tesseract 평가 포함 결정 시 train 검증 데이터로 Bui를 학습하고 bui_tesseract.yaml·.pt와 학습 기록을 저장·로딩 확인한다. 제외 결정이면 미실행 사유를 기록한다.~~ (제외: 2026-11-21 사용자 결정) (근거: BaselineBuiSelection)
- [x] W4: 비교군 단위 테스트를 실제 실행하고 엔진별 설정·호출 수·정답 격리 경로를 확인한다. (근거: BaselineOcrParity)
- [x] W4: 선택 엔진별 train 입력에서 DocRes의 실제 복원→공통 OCR 추론과 예측·지표 저장을 점검하고 소스 검사와 구분하며, DocRes 코드 커밋(`.tools/DocRes`의 HEAD)과 가중치 경로를 `metrics.json`의 `meta`에 기록한다. (근거: BaselineDocResRestoration) — 3621b53(QA 통과, 2026-11-27)

- [x] W4: AgenticIR 원 논문·부록(`references/agenticir_*.pdf`, 커밋 제외)에서 사용 LLM·VLM, 도구 목록과 가중치, 탐색·반성·rollback 알고리즘, 하이퍼파라미터를 쪽·절과 함께 설정 대응표로 정리하고 논문에 없는 세부는 "논문 미기재, 구현 선택"으로 표시한다. (근거: BaselineAgenticIr)
- [x] W4: 설정 대응표를 바탕으로 최소 재구현을 만들어 train 사진 몇 장에서 도구 실행·DepictQA 평가의 줄 이미지 적용 가능성을 점검하고, 실패 지점·필요한 입력 변환과 함께 리더에게 보고해 확인받는다. (근거: BaselineAgenticIr)
- [ ] W4: 리더 확인 후 공개 코드 없이 논문 설명에 따라 AgenticIR 재구현을 완성하고 원 논문 설정으로 줄 이미지 입력 방식을 train에서 확정해 복원→공통 OCR·줄 대응·정답 격리를 점검하며 재구현 코드 커밋·모델·가중치·설정을 기록한다. `run_baseline`에 `--method agenticir`를 추가해 9절의 비교군 경로·형식으로 낸다. 재구현 코드의 커밋 SHA는 리더가 커밋한 뒤 기록하며, W4의 완료 판정은 나머지 조건으로 한다. (근거: BaselineAgenticIr) — 재구현 커밋 0c5031d(QA 통과, 2026-11-27). 점검용 대체 모델(qwen3.8:27b, stand_in) 실행이며 "원 논문 설정"은 사용자 결정 대기로 미충족.

## 6. experiments

- [ ] W3: 제안 시스템(agent-base 에이전트 + OCR-ACI)과 비에이전트 방법의 B-MOD 난이도별(easy/medium/hard·전체) 비교와 Oracle 상한 보고를 RQ1로 수행한다. RQ1 합성 세트 보고는 제외한다. (근거: ExperimentRqOne)
- [ ] W3: EasyOCR 단일 엔진의 B-MOD 난이도별 판단 신호와 실제 오류율의 관계를 RQ2로 분석하고, 열화 유형별·엔진 간 분석은 미충족으로 논문 한계에 명시한다(2026-11-22 사용자 결정). (근거: ExperimentRqTwo)
- [ ] W3: paired 검정 방법을 확정하고 B-MOD valid의 같은 200장(seed 0)·EasyOCR·1회 실행으로 비에이전트·AgenticIR(재구현)·agent-base 에이전트 ± OCR-ACI·OpenHands·smolagents(일반화 확인) ± OCR-ACI의 CER/WER 주 비교표와 제출 완료율·효율을 사진별 대응으로 보고한다. (근거: ExperimentAciComparison)
- [ ] W3: ablation 단계(방식 토론 뒤)에 W1이 구현·검증한 C−feedback·C−rollback·C−discrete·C−history를 같은 모델·엔진·사진 집합의 agent-base 에이전트 + OCR-ACI 전체 구성과 각각 비교한다. (근거: ExperimentAblations)
- [ ] W3: 사용자 선택과 비전 검증을 마친 여러 LLM마다 agent-base 에이전트 ± OCR-ACI 짝 행을 반복하고, OpenHands·smolagents ± OCR-ACI 짝 행은 로컬 주 모델에서만 실행하며(2026-11-22 사용자 결정), 비에이전트·고정 설정 AgenticIR 결과는 공통 사용하고 모델 ID·설정을 기록한다. (근거: ExperimentMultipleLlms)
- [ ] W3: OpenHands·smolagents 각각 ACI 유무만 다른 짝 비교를 수행하고 정확도·제출 완료율·효율과 프레임워크 간 설정 차이를 보고하며 추가 범용 에이전트는 포함하지 않는다. (근거: ExperimentAgentComparison)
- [ ] W3: 본 실험 전에 train 검증 분할에서 ACI 없는 agent-base 에이전트의 실패 유형을 관찰·분류하고 ACI 설계 가설의 관찰 근거를 기록한다. (근거: ExperimentPilotFailureObservation)
- [ ] W3: train 파일럿 실측으로 기본 구성(ablation 제외)의 조건·모델별 사진당 토큰·시간·모델 호출 수와 200장 본 실험 총량을 추정하고, 로컬 모델은 GPU 점유 시간, API 모델은 단가 기준일을 붙인 금액으로 나눠 W0에 인계하며, ablation 비용은 ablation 단계에서 따로 추정한다(2026-11-22 사용자 결정). (근거: ExperimentBudgetEstimate)
- [ ] W3: 사진·줄 단위와 턴·캐시 토큰·시간·최종 채점 OCR 비용의 집계 범위를 확정하고 OCR 및 VLM 호출 수·제출 완료율과 함께 보고한다. (근거: ExperimentCostReport)
- [ ] W3: 무처리보다 악화된 사례를 필터·판단 신호 이력으로 분석하고, 선택 사례에 연구자가 사진을 보고 판단한 열화 특성을 정성 관찰로 붙인다(열화 유형별 집계 수치는 내지 않음, 2026-11-23 사용자 결정). (근거: ExperimentFailureAnalysis)
- [ ] W3: 검증에서 설정·지침·프롬프트를 고정하고 B-MOD valid 테스트를 수행하며 예비 255줄 결과를 본 실험과 구분한다. (근거: ExperimentHeldOutEvaluation)

- [x] W3: main.yaml과 experiment run을 공통 valid 200장(seed 0)·1회 실행·EasyOCR 주 비교표(AgenticIR 재구현·agent-base·OpenHands·smolagents 포함)·여러 LLM의 행렬로 개편하고 네 ablation은 같은 구조로 표현하되 실행은 ablation 단계에서 하며, 기록 식별자로 재개를 판정한다. (근거: ExperimentManifestMigration)
- [x] W3: report·failures·rq2를 새 기록으로 개편하고 턴·캐시 토큰·제출 완료율·paired 검정·실패 과제 누락을 집계한다. 기존 `spearman`은 동점을 인덱스 순서로 깨뜨려 동점인 신호에도 임의의 상관값을 내므로 평균 순위로 고치고 동점 테스트를 추가하며, 보고서의 `(subset)` = preliminary 문구는 200장 본 실험에 붙지 않게 고친다. (근거: ExperimentAnalysisMigration)
- [x] W3: 실험 단위 테스트를 실행·보완하여 공통 사진 ID·실행 간 출력 격리·실패 포함 집계·서로 다른 설정의 재사용 차단을 검증한다. (근거: ExperimentManifestMigration)
- [x] W2·W3: W1·W2 통합 후 train 사진으로 agent-base ± OCR-ACI(핵심 경로)를 먼저, 이어서 OpenHands·smolagents ± OCR-ACI를 실제 실행해 정답 격리·제출/미제출·한도 초과·공통 OCR·비용 기록·보고서 생성까지 점검한 뒤 전체 회귀를 실행한다. (근거: ExperimentIntegrationVerification)

## 7. deliverables

- [ ] W6: 문헌 조사로 새로움 주장의 근거를 확인하고 검색 출처·검색어·날짜와 가장 가까운 연구를 기록한다. (근거: DeliverableRelatedWork)
- [ ] W6: 복원 에이전트·문서 복원과 OCR 전처리·에이전트 인터페이스 범주로 5절 관련 연구를 작성한다. (근거: DeliverableRelatedWork)
- [ ] W6: 참고문헌을 정리하고 smolagents 등 소프트웨어의 공식 인용 형식과 사용 버전·커밋을 적는다. (근거: DeliverableRelatedWork)
- [ ] W6: 제출 전에 참고문헌의 저자·연도·제목·식별자와 인용 주장을 원문과 대조한다. (근거: DeliverableRelatedWork)
- [ ] W6: 논문 2절의 ACI 필요성·관찰 기반 원칙과 3절의 원칙별 OCR-ACI 구현을 나누어 초안을 작성한다. (근거: DeliverablePaperStructure)
- [ ] W6: train 파일럿 기록으로 2절의 실패 사례와 원칙 이름·개수를 확정하고 관찰하지 않은 실패를 사실로 쓰지 않는지 확인한다. (근거: DeliverableObservedMotivation)
- [ ] W6: 4절 결과 표·그림에서 각 원칙과 대응 ablation의 정확도·비용 결과를 연결하고 실제 제거 범위에 맞춰 해석한다. (근거: DeliverablePrincipleEvidence)
- [ ] W6: 4절에 데이터·평가 규약과 실험 설정을 밝히고 주 비교표·RQ1·RQ2·paired 검정·효율·실패 분석 결과를 실행 기록의 수치로 서술한다. (근거: DeliverablePaperStructure)
- [ ] W6: 판단 신호·비교군 보정과 런타임·버전 세부를 부록에 정리하고 본문의 원칙·도구 설명과 구분한다. (근거: DeliverablePaperStructure)
- [ ] W6: 200장 subset·seed·모델 목록·묶음 비교·구성요소 제거 범위·AgenticIR 도구 공간 차이·1회 실행의 한계와 RQ2의 열화 유형별·엔진 간 분석 미충족을 논문에 명시한다(2026-11-22 사용자 결정). (근거: DeliverableReportedLimits)
- [ ] W6: 결과 확정 후 제목·초록·서론 기여·결론을 작성하고 확인하지 않은 기여를 쓰지 않았는지 결과와 대조한다. (근거: DeliverableFramingSections)
- [ ] W6: 주 비교표와 아키텍처 그림을 확정 실행 기록·실제 구현과 대조해 만든다. (근거: DeliverablePaperFigures)
- [ ] W6: 선택 기준을 밝힌 정성 예시 그림을 만든다. (근거: DeliverablePaperFigures)
- [ ] W6: 발표 2026-12-01·19장 이내를 적용하고 템플릿은 제공받은 뒤 적용하여 논문과 같은 논리·수치의 프로젝트 발표 pptx를 작성·대조한다. (근거: DeliverablePresentationDeck)
- [ ] W6: 원고·슬라이드의 렌더링과 수치를 최종 확인하고 발표 시간에 맞춘 발표 메모와 리허설을 준비한다. (근거: DeliverablePresentationDeck)
- [ ] ~~W6: 최종 보고를 별도 보고서로 결정하면 논문과 같은 수치·한계로 보고서를 작성·검수·인계한다.~~ (제외: 최종 보고를 CVPR 형식 보고서로 확정, 2026-11-21 사용자 결정) (근거: DeliverablePaperStructure)
- [ ] W6: 논문·발표 파일을 저장소 안에 두고 .git/info/exclude로 커밋에서 제외한 실제 경로와 재현·인계 방법을 확정하고 references/를 커밋하거나 배포 링크로 참조하지 않는지 확인한다. (근거: DeliverableArtifactLocation)
