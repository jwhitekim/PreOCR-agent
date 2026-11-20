# 실험 요구사항 v0.3

### Requirement: ExperimentRqOne
RQ1 실험은 SHALL 제안 시스템과 무처리·고정 파이프라인·Bui 등·DocRes의 CER/WER을 데이터 세트와 OCR 엔진별로 비교하고 Oracle 상한을 별도로 제시한다.

#### Scenario: 정확도 비교 보고
- GIVEN 동일한 평가 규약으로 산출한 각 방법의 결과가 있다
- WHEN RQ1을 분석한다
- THEN 비에이전트 참고 비교로 합성 세트와 B-MOD 및 엔진별 결과를 구분하고 B-MOD는 easy/medium/hard와 전체를 함께 보고한다

### Requirement: ExperimentRqTwo
RQ2 실험은 SHALL OCR 신뢰도·사전 단어 비율과 실제 오류율의 관계를 평가하고 열화 유형·OCR 엔진별로 판단 신호의 유효성과 한계를 분석한다.

#### Scenario: 신호가 오류를 대변하지 못한 경우
- GIVEN 검증에서 고정한 판단 신호와 테스트 평가 오류율이 있다
- WHEN RQ2를 분석한다
- THEN 신호와 실제 CER의 일치도 및 불일치 사례를 열화·엔진별로 보고하고 테스트 결과로 신호를 다시 튜닝하지 않는다

### Requirement: ExperimentAciComparison
ACI 비교 실험은 SHALL 같은 LLM에서 A(무처리)·B(OpenHands agent)·C(OpenHands agent + OCR-ACI)의 CER/WER·제출 완료율·효율 지표를 동일 평가 대상과 OCR 설정으로 비교한다.

#### Scenario: 전문화의 정확도와 비용 비교
- GIVEN 같은 모델과 고정한 B·C 공통 실행 설정 및 같은 사진 집합이 있다
- WHEN 에이전트 없는 A와 B·C를 비교한다
- THEN 사진별 대응을 유지해 CER/WER·제출 완료율·턴·캐시 포함 프롬프트 토큰·시간·OCR 및 VLM 호출 수를 보고하고 사진 단위 paired 검정을 수행한다

### Requirement: ExperimentAblations
Ablation 실험은 SHALL C−feedback·C−rollback·C−discrete·C−history의 네 ACI 구성요소 제거 조건을 전체 C와 비교한다.

#### Scenario: 필수 구성요소 제거 실험
- GIVEN 전체 C와 네 ablation 조건이 같은 LLM·평가 대상·OCR 설정을 사용한다
- WHEN 각 제거 조건을 실행한다
- THEN OCR 텍스트·신뢰도 숨김, 신호 확인 없는 첫 유효 계획 채택, 이산 수준 대신 자유 파라미터 및 관련 검사 완화, 이력 요약 대신 전체 관찰 유지에 따른 정확도·비용 차이를 각각 보고한다

### Requirement: ExperimentMultipleLlms
모델 비교 실험은 SHALL 여러 비전 입력 지원 LLM에서 A·B·C를 비교하고 모델 ID·실행 설정을 기록한다.

#### Scenario: 필수 여러 LLM 비교
- GIVEN 모델 목록은 미정, 구현 시 확정하며 선택 모델이 비전 입력을 지원한다
- WHEN 검증에서 설정을 고정한 뒤 모델별 실험을 수행한다
- THEN 여러 모델 각각에서 B·C를 같은 모델·공통 설정으로 비교하고 LLM 비의존 A 결과와 모델 ID·설정을 함께 보고한다

### Requirement: ExperimentAgentComparison
에이전트 비교 실험은 SHALL B 외 다른 범용 에이전트와 OCR-ACI 제안 시스템을 같은 평가 대상과 OCR 설정에서 비교한다.

#### Scenario: 다른 범용 에이전트 비교
- GIVEN 추가 에이전트 목록·실행 설정은 미정, 구현 시 확정한다
- WHEN 추가 에이전트와 C를 비교한다
- THEN 사용 LLM·에이전트·버전·설정을 명시하고 CER/WER·제출 완료율·효율 지표 및 실행 조건 차이를 보고한다

### Requirement: ExperimentPilotFailureObservation
파일럿 절차는 SHALL 본 실험 전에 train 검증 분할에서 B의 실패 유형을 관찰·분류하고 테스트를 사용하지 않은 관찰 근거로 ACI 설계 동기를 확인한다.

#### Scenario: 가설과 관찰 구분
- GIVEN OCR-ACI의 설계 동기가 아직 관찰로 확인되지 않은 가설이다
- WHEN train 검증 분할에서 B의 실행을 관찰한다
- THEN 실제로 관찰한 실패 유형과 설계 가설을 구분해 기록하고 테스트 결과를 지침·프롬프트 확정에 사용하지 않는다

### Requirement: ExperimentCostReport
비용 분석은 SHALL 사진당 에이전트 턴 수·프롬프트 토큰(캐시 포함)·처리 시간·OCR 및 VLM 호출 수·제출 완료율을 보고하고 사진 단위 결정과 줄 단위 OCR 비용을 구분한다.

#### Scenario: 사진 그룹의 비용 집계
- GIVEN 성공·실패 과제의 사진별 결정과 줄별 OCR 실행 기록이 있다
- WHEN 방법별 비용을 비교한다
- THEN 턴·토큰·호출 수·시간의 집계 단위와 측정 범위 및 캐시 처리 방식을 명시하고 제출 완료율을 함께 보고한다

### Requirement: ExperimentFailureAnalysis
실패 분석은 SHALL 무처리보다 정확도가 악화된 사례를 열화 유형과 OCR 엔진별로 분석한다.

#### Scenario: 성능 악화 원인 확인
- GIVEN 무처리보다 오류가 늘어난 이미지와 전처리·점수 이력이 있다
- WHEN 실패 사례를 정리한다
- THEN 이미지 열화·적용 필터·OCR 엔진·판단 신호와 실제 오류의 관계를 근거로 한계를 설명한다

### Requirement: ExperimentHeldOutEvaluation
실험 절차는 SHALL B-MOD valid를 테스트 전용으로 유지하고 별도 검증에서 설정을 확정하며 작은 예비 결과와 본 실험 결과를 구분한다.

#### Scenario: 본 실험 설정 확정
- GIVEN B-MOD valid와 원본이 분리된 검증 데이터가 있다
- WHEN 전처리·판단 신호·에이전트 설정과 지침·프롬프트를 선택한다
- THEN 검증 평가만 사용하여 설정을 고정한 뒤 테스트를 수행한다

#### Scenario: 예비 결과 인용
- GIVEN valid easy 일부 255줄의 무처리 예비 결과를 인용한다
- WHEN 결과 문서나 보고서를 작성한다
- THEN EasyOCR CER 24.1%·WER 51.3%와 Tesseract CER 37.0%·WER 43.8%를 작은 표본의 예비치로 표시하고 본 실험 성능으로 일반화하지 않는다
