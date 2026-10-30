# 전체 구현 체크리스트 v0.2

기준일은 2026-10-30이다. `[x]`는 각 항목에 적힌 방식(코드 확인, 단위 테스트, 예비 실행)으로 확인한 항목이다. 평가 기반 기능의 완료와 전체 비교 실험의 완료는 구분한다.

작업 순서는 evaluation → filter-tools → judgment-signals → vlm-agent → baselines → experiments이다. baselines의 직접 의존은 evaluation·filter-tools이며, experiments는 모든 capability에 의존한다. 미정 값은 구현 시 확정해 design에 기록한다.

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
- [ ] arXiv 본문 줄 추출·Augraphy 합성·로딩·원본 단위 분리·OCR 줄 대응을 구현하고 같은 지표로 평가되는지 검증한다. (근거: EvaluationSyntheticDataset)

## 2. filter-tools

- [ ] 약 10종의 최종 도구 목록(기울기 보정 포함, 휘어짐 펴기 등 기하 보정 제외)을 확정하고 구현·확인한다. (근거: FilterSpatialCatalog)
- [ ] 필터별 3단계 파라미터 수치를 확정하고 선택 단계와 실제 값을 확인할 수 있게 구현한다. (근거: FilterParameterLevels)
- [ ] 순차 실행·적용 이력과 에이전트 계획의 3단계 초과 차단(고정 기준선은 제외)을 구현·확인한다. (근거: FilterCompositionLimit)

## 3. judgment-signals

- [ ] 사전·토큰화·엔진 신뢰도 집계·빈 출력 처리를 확정하고 두 신호 및 결합 점수를 구현한다. (근거: JudgmentSignalInputs)
- [ ] 검증셋에서 실제 CER과의 일치도 기준·결합 방식·개선 판정 기준을 확정하고 테스트 전에 고정한다. (근거: JudgmentCalibration)
- [ ] 추론 점수 계산에 정답·실제 오류율·Oracle 결과가 유입되지 않는지 확인한다. (근거: JudgmentGroundTruthIsolation)

## 4. vlm-agent

- [ ] Gemini 모델 ID를 확정하고 temperature 0의 인식·필터 계획 및 모델·실험 날짜 기록을 구현한다. (근거: AgentPlanningContext)
- [ ] 인식·스케줄링·실행·반성·재스케줄링·종료를 잇는 상태 전이를 구현한다. (근거: AgentExecutionCycle)
- [ ] 판단 신호의 개선 여부로 상태를 유지·복구하고 이미지·이력·OCR·점수의 대응이 보존되는지 확인한다. (근거: AgentSignalRollback)
- [ ] OCR 호출 예산·정체·동점 규칙을 확정하고 종료 시 최고 판단 점수 결과를 반환하게 한다. (근거: AgentTermination)
- [ ] B-MOD 줄 묶음의 VLM 입력·점수 집계를 확정하고 사진별 동일 전처리를 구현·확인한다. (근거: AgentPhotoPolicy)

## 5. baselines

- [ ] 기존 none 경로를 전체 공통 비교 절차의 무처리 기준선으로 편입·검증한다. (근거: BaselineUnprocessed)
- [ ] 5단계 고정 파이프라인의 파라미터를 검증셋 평균 CER로 확정하고 모든 이미지에 동일 적용한다. (근거: BaselineFixedPipeline)
- [ ] Bui 등의 CNN 단일 필터 선택을 재구현하고 공통 OCR 평가에 연결한다. (근거: BaselineBuiSelection)
- [ ] DocRes 코드·가중치·적용 범위를 확정하고 공통 OCR 평가에 연결한다. (근거: BaselineDocResRestoration)
- [ ] Oracle 부분집합·후보 범위·최상 선택 기준을 확정하고 정답 사용을 Oracle 평가에 격리한다. (근거: BaselineOracleBound)
- [ ] 엔진별 모든 비교군의 OCR 설정과 평가 대상이 같은지 확인한다. (근거: BaselineOcrParity)

## 6. experiments

- [ ] 데이터 세트·엔진·B-MOD 난이도별 RQ1 비교와 Oracle 상한 보고를 수행한다. (근거: ExperimentRqOne)
- [ ] 고정한 판단 신호와 실제 오류율의 관계 및 열화·엔진별 한계를 RQ2로 분석한다. (근거: ExperimentRqTwo)
- [ ] 반성 없는 1회 결정과 OCR 피드백 없는 이미지 전용 ablation을 수행한다. (근거: ExperimentAblations)
- [ ] 오픈 VLM 교체 실험을 수행할지 결정하고 수행 시 모델·설정과 별도 결과를 남긴다. (근거: ExperimentAblations)
- [ ] 사진·줄 단위와 시간 측정 범위를 확정하고 OCR·VLM 호출 수 및 처리 시간을 보고한다. (근거: ExperimentCostReport)
- [ ] 무처리보다 악화된 사례를 열화·엔진·필터·판단 신호 이력으로 분석한다. (근거: ExperimentFailureAnalysis)
- [ ] 검증에서 설정을 고정하고 B-MOD valid 테스트를 수행하며 예비 255줄 결과를 본 실험과 구분한다. (근거: ExperimentHeldOutEvaluation)
