# 전체 구현 체크리스트 v0.3

기준일은 2026-11-20이다. `[x]`는 각 항목에 적힌 방식(코드 확인, 단위 테스트, 예비 실행)으로 확인한 항목이다. 평가 기반 기능의 완료와 전체 비교 실험의 완료는 구분한다.

작업 순서는 evaluation → filter-tools → judgment-signals → ocr-aci → baselines → experiments이다. baselines의 직접 의존은 evaluation·filter-tools이며, experiments는 모든 capability에 의존한다. 미정 값은 구현 시 확정해 design에 기록한다. 기존 `[x]`는 기존 경로에서 확인한 범위이며 새 OpenHands 통합의 완료를 뜻하지 않는다.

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

- [x] 약 10종의 최종 도구 목록(기울기 보정 포함, 휘어짐 펴기 등 기하 보정 제외)을 확정하고 구현·확인한다. (근거: FilterSpatialCatalog)
- [x] 필터별 3단계 파라미터 수치를 확정하고 선택 단계와 실제 값을 확인할 수 있게 구현한다. (근거: FilterParameterLevels)
- [x] 순차 실행·적용 이력과 에이전트 계획의 3단계 초과 차단(고정 기준선은 제외)을 구현·확인한다. (근거: FilterCompositionLimit)

## 3. judgment-signals

- [x] 사전·토큰화·엔진 신뢰도 집계·빈 출력 처리를 확정하고 두 신호 및 결합 점수를 구현한다. (근거: JudgmentSignalInputs)
- [x] 검증셋에서 실제 CER과의 일치도 기준·결합 방식·개선 판정 기준을 확정하고 테스트 전에 고정한다. (근거: JudgmentCalibration)
- [x] 추론 점수 계산에 정답·실제 오류율·Oracle 결과가 유입되지 않는지 확인한다. (근거: JudgmentGroundTruthIsolation)

## 4. ocr-aci

기존 자체 루프로 구현했던 상태 전이·복구·종료·사진별 계획은 새 OCR-ACI의 완료로 치지 않는다. 아래는 모두 구현 전이다.

- [ ] OpenHands 버전·최대 턴·시간 제한·B의 필터 코드 제공 여부를 확정하고, B·C의 같은 LLM·CodeActAgent·temperature 0·웹 및 MCP 끔·같은 과제문과 C 전용 패키지·지침·이미지 구분을 구현·검증한다. (근거: AciOpenHandsSpecialization)
- [ ] 줄 몽타주·현재 OCR 텍스트·신뢰도·허용 도구 목록을 반환하는 사진 보기 도구를 구현·검증한다. (근거: AciPhotoObservation)
- [ ] 계획 전체 검증과 전처리·공통 OCR·판단 점수·유지/복구 피드백을 구현하고 잘못된 도구·수준·길이·형식은 OCR 없이 거부하는지 확인한다. (근거: AciPlanAction)
- [ ] 판단 신호 개선 시만 상태를 유지하고 계획·이미지·OCR·점수의 대응을 복구하며 VLM 설명으로 판정을 바꾸지 않는지 확인한다. (근거: AciSignalRollback)
- [ ] 최고 상태·시도 요약 조회와 이미 시도한 계획의 OCR 없는 무개선 처리를 구현·검증한다. (근거: AciHistorySummary)
- [ ] 검증에서 고정한 평가 예산·정체·오류 한도 및 제출에 따른 최고 상태 확정과 동점 규칙을 ACI 도구 내부에 구현·검증한다. (근거: AciTermination)
- [ ] 사진 1장당 OpenHands 과제 1개로 실행하고 같은 사진의 모든 대상 줄에 같은 전처리 계획을 적용하는지 확인한다. (근거: AciPhotoPolicy)
- [ ] B·C 컨테이너에 해당 사진의 줄 이미지만 제공하고 정답·전사 목록·다른 사진·보정 결과·trajectories 접근을 격리·확인한다. (근거: AciGroundTruthIsolation)
- [ ] 전처리 결과 제출 형식을 확정하고 텍스트 직접 제출 차단·공통 OCR 채점·미제출 및 시간/턴 초과의 누락 채점·제출 완료율 보고를 구현·검증한다. (근거: AciSubmissionScoring)
- [ ] 사진별 모델 ID·실험 날짜·OpenHands 버전·조건·설정·종료 상태·턴·캐시 포함 프롬프트 토큰·시간·OCR 및 VLM 호출 수를 실패 과제까지 기록한다. (근거: AciRunRecord)

## 5. baselines

- [x] 기존 none 경로를 전체 공통 비교 절차의 무처리 기준선으로 편입·검증한다. (근거: BaselineUnprocessed)
- [x] 5단계 고정 파이프라인의 파라미터를 검증셋 평균 CER로 확정하고 모든 이미지에 동일 적용한다. (근거: BaselineFixedPipeline)
- [x] Bui 등의 CNN 단일 필터 선택을 재구현하고 공통 OCR 평가에 연결한다. (근거: BaselineBuiSelection)
- [x] DocRes 코드·가중치·적용 범위를 확정하고 공통 OCR 평가에 연결한다. (근거: BaselineDocResRestoration)
- [x] Oracle 부분집합·후보 범위·최상 선택 기준을 확정하고 정답 사용을 Oracle 평가에 격리한다. (근거: BaselineOracleBound)
- [x] 엔진별 모든 비교군의 OCR 설정과 평가 대상이 같은지 확인한다. (근거: BaselineOcrParity)

## 6. experiments

- [ ] 데이터 세트·엔진·B-MOD 난이도별 비에이전트 참고 비교와 Oracle 상한 보고를 RQ1로 수행한다. (근거: ExperimentRqOne)
- [ ] 고정한 판단 신호와 실제 오류율의 관계 및 열화·엔진별 한계를 RQ2로 분석한다. (근거: ExperimentRqTwo)
- [ ] 반복 횟수·paired 검정 방법을 확정하고 B-MOD valid 사진 200장(seed 0)에서 같은 LLM의 A·B·C 정확도·제출 완료율·효율을 사진별로 대응해 비교한다. (근거: ExperimentAciComparison)
- [ ] C−feedback·C−rollback·C−discrete·C−history를 구현하고 검증에서 자유 파라미터·검사 완화 세부를 고정한 뒤 전체 C와 각각 비교한다. (근거: ExperimentAblations)
- [ ] 여러 비전 입력 지원 LLM 목록을 확정하고 각 모델의 A·B·C 비교와 모델 ID·설정을 기록한다. (근거: ExperimentMultipleLlms)
- [ ] B 외 다른 범용 에이전트 목록·실행 설정을 확정하고 같은 대상·OCR의 정확도·제출 완료율·효율 및 실행 조건 차이를 보고한다. (근거: ExperimentAgentComparison)
- [ ] 본 실험 전에 train 검증 분할에서 B 실패 유형을 관찰·분류하고 ACI 설계 가설의 관찰 근거를 기록한다. (근거: ExperimentPilotFailureObservation)
- [ ] 사진·줄 단위와 턴·캐시 토큰·시간·최종 채점 OCR 비용의 집계 범위를 확정하고 OCR 및 VLM 호출 수·제출 완료율과 함께 보고한다. (근거: ExperimentCostReport)
- [ ] 무처리보다 악화된 사례를 열화·엔진·필터·판단 신호 이력으로 분석한다. (근거: ExperimentFailureAnalysis)
- [ ] 검증에서 설정·지침·프롬프트를 고정하고 B-MOD valid 테스트를 수행하며 예비 255줄 결과를 본 실험과 구분한다. (근거: ExperimentHeldOutEvaluation)
