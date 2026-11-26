# 실험 요구사항 v0.5

### Requirement: ExperimentRqOne
RQ1 실험은 SHALL 제안 시스템과 무처리·고정 파이프라인·Bui 등·DocRes의 CER/WER을 데이터 세트와 OCR 엔진별로 비교하고 Oracle 상한을 별도로 제시한다.

#### Scenario: 정확도 비교 보고
- GIVEN 동일한 평가 규약으로 산출한 각 방법의 결과가 있다
- WHEN RQ1을 분석한다
- THEN 제안 시스템(agent-base 에이전트 + OCR-ACI)과 비에이전트 방법을 B-MOD·EasyOCR 결과로 비교하고 B-MOD는 easy/medium/hard와 전체를 함께 보고한다

### Requirement: ExperimentRqTwo
RQ2 실험은 SHALL OCR 신뢰도·사전 단어 비율과 실제 오류율의 관계를 평가하고 판단 신호의 유효성과 한계를 분석하되, 이번 연구는 EasyOCR 단일 엔진과 B-MOD 난이도별 분석으로 한정하며 열화 유형별·OCR 엔진 간 분석은 미충족으로 명시한다(2026-11-22 사용자 결정).

#### Scenario: 신호가 오류를 대변하지 못한 경우
- GIVEN 검증에서 고정한 판단 신호와 테스트 평가 오류율이 있다
- WHEN RQ2를 분석한다
- THEN 신호와 실제 CER의 일치도 및 불일치 사례를 B-MOD 난이도별로 보고하고 테스트 결과로 신호를 다시 튜닝하지 않는다

#### Scenario: RQ2 범위 한계 명시
- GIVEN 이번 RQ2의 OCR 엔진은 EasyOCR 단일 엔진이고 분석 단위는 B-MOD 난이도별이라는 사용자 결정(2026-11-22)이 있다
- WHEN RQ2 결과를 보고한다
- THEN 열화 유형별·OCR 엔진 간 분석을 미충족으로 표시하고 논문 한계에 명시한다

### Requirement: ExperimentAciComparison
주 비교 실험은 SHALL B-MOD valid의 같은 200장(seed 0)·EasyOCR·1회 실행으로 비에이전트(무처리·고정 파이프라인·Bui 등·DocRes)·AgenticIR(재구현)·agent-base 에이전트(ACI 없음과 + OCR-ACI)·범용 에이전트(OpenHands·smolagents 각각 ± OCR-ACI)의 CER/WER을 한 표에 보고하고 제출 완료율·효율 및 사진 단위 paired 비교를 함께 제시한다. 2026-11-26 축소 결정으로 OpenHands·smolagents 행은 같은 200장 중 50장 부분집합에서 보고하고 표에 그 범위를 표시한다.

#### Scenario: 주 비교표 작성
- GIVEN 공통 사진 집합·OCR 설정과 각 방법의 실행 결과가 있다
- WHEN 주 비교표를 작성한다
- THEN 구분·방법·Model·CER·WER 열로 모든 방법을 보고하며 AgenticIR은 "재구현(re-implementation)"으로 표기하고 원 논문 설정을 함께 표시하고, agent-base + OCR-ACI 행은 제안으로, OpenHands·smolagents ± OCR-ACI 행은 같은 ACI의 일반화 확인으로 표시하며, 제출 완료율·턴·캐시 포함 토큰·시간·OCR 및 VLM 호출 수와 사진 단위 paired 검정을 함께 보고한다

#### Scenario: 짝 행의 조건 일치
- GIVEN 같은 범용 에이전트의 ACI 없는 조건과 + OCR-ACI 조건이 있다
- WHEN 같은 사진에서 짝 비교를 실행한다
- THEN 같은 LLM·프레임워크 버전·temperature 0·최대 턴·웹 및 MCP 끔·과제문을 적용하고 OCR-ACI 패키지·지침과 이를 위한 실행 환경만 다르게 둔다

### Requirement: ExperimentAblations
Ablation 실험은 SHALL 대표 에이전트인 agent-base 에이전트 + OCR-ACI에서 C−feedback·C−rollback·C−discrete·C−history의 네 ACI 구성요소 제거 조건을 전체 구성과 비교한다.

#### Scenario: 필수 구성요소 제거 실험
- GIVEN agent-base 에이전트 + OCR-ACI 전체 구성과 네 ablation 조건이 같은 LLM·평가 대상·OCR 설정을 사용한다(네 제거 조건의 구현 방식은 사용자 결정 대기이며, ablation 구현·실행은 모든 실험 후 방식 토론 뒤의 별도 단계다)
- WHEN 각 제거 조건을 실행한다
- THEN OCR 텍스트·신뢰도 숨김, 신호 확인 없는 첫 유효 계획 채택, 이산 수준 대신 자유 파라미터 및 관련 검사 완화, 이력 요약 대신 전체 관찰 유지에 따른 정확도·비용 차이를 각각 보고한다

### Requirement: ExperimentMultipleLlms
모델 비교 실험은 SHALL 여러 비전 입력 지원 LLM에서 agent-base 에이전트 ± OCR-ACI 짝 행을 반복하고 모델 ID·실행 설정을 기록하며, OpenHands·smolagents ± OCR-ACI 짝 행은 로컬 주 모델에서만 실행한다(2026-11-22 사용자 결정). 2026-11-26 축소 결정으로 추가 모델은 게이트웨이 모델 1~2개로 하고, 개수는 파일럿 비용 추정 뒤 정한다.

#### Scenario: 필수 여러 LLM 비교
- GIVEN 모델 목록은 design 7절의 결정(로컬 주 모델, 게이트웨이 추가 모델 claude-haiku-5.5·gpt-5-nano)을 따르며 모델별·프레임워크별 비전 전달을 검증한다
- WHEN 검증에서 설정을 고정한 뒤 모델별 실험을 수행한다
- THEN 각 모델에서 agent-base 에이전트 ± OCR-ACI 짝 행을 같은 모델·공통 설정으로 비교하고 OpenHands·smolagents 짝 행은 로컬 주 모델에서만 수행하며, 비에이전트와 원 논문 고정 설정의 AgenticIR 결과는 공통 사용하며 모델 ID·설정을 보고한다

### Requirement: ExperimentAgentComparison
범용 에이전트 비교 실험은 SHALL OpenHands와 smolagents 각각에서 ACI 유무만 다른 두 조건을 같은 LLM·평가 대상·OCR 설정으로 비교하며, 범용 에이전트 비교 대상은 이 두 개로 한정한다. 2026-11-26 축소 결정으로 이 비교는 valid200 중 50장 부분집합에서 수행한다.

#### Scenario: 두 프레임워크의 짝 비교
- GIVEN OpenHands·smolagents의 버전·공통 설정과 OCR-ACI 전달 경로를 검증에서 고정했다
- WHEN 각 프레임워크의 ACI 없는 조건과 + OCR-ACI 조건을 실행한다
- THEN 짝 행별 CER/WER·제출 완료율·효율과 프레임워크·버전·설정을 기록하고 프레임워크 사이의 실행 조건 차이를 보고한다

#### Scenario: 추가 범용 에이전트 제외
- GIVEN mini-swe-agent·상용 CLI 등 추가 범용 에이전트를 넣지 않는다는 사용자 결정(2026-11-21)이 있다
- WHEN 비교 에이전트 범위를 확정한다
- THEN OpenHands·smolagents 두 개만 비교 대상으로 유지하고 추가 후보는 연동·실행하지 않는다

### Requirement: ExperimentPilotFailureObservation
파일럿 절차는 SHALL 본 실험 전에 train 검증 분할에서 ACI 없는 agent-base 에이전트의 실패 유형을 관찰·분류하고 테스트를 사용하지 않은 관찰 근거로 ACI 설계 동기를 확인한다.

#### Scenario: 가설과 관찰 구분
- GIVEN OCR-ACI의 설계 동기가 아직 관찰로 확인되지 않은 가설이다
- WHEN train 검증 분할에서 ACI 없는 agent-base 에이전트의 실행을 관찰한다
- THEN 실제로 관찰한 실패 유형과 설계 가설을 구분해 기록하고 테스트 결과를 지침·프롬프트 확정에 사용하지 않는다

### Requirement: ExperimentCostReport
비용 분석은 SHALL 사진당 에이전트 턴 수·프롬프트 토큰(캐시 포함)·처리 시간·OCR 및 VLM 호출 수·제출 완료율을 보고하고 사진 단위 결정과 줄 단위 OCR 비용을 구분한다.

#### Scenario: 사진 그룹의 비용 집계
- GIVEN 성공·실패 과제의 사진별 결정과 줄별 OCR 실행 기록이 있다
- WHEN 방법별 비용을 비교한다
- THEN 턴·토큰·호출 수·시간의 집계 단위와 측정 범위 및 캐시 처리 방식을 명시하고 제출 완료율을 함께 보고한다

### Requirement: ExperimentBudgetEstimate
실험 계획은 SHALL train 파일럿의 실측 토큰·시간·호출 수로 본 실험 행렬의 비용을 추정하고 사용자 승인 후 본 실행을 시작한다.

#### Scenario: 본 실행 전 비용 승인
- GIVEN 기본 구성(범용 에이전트 짝 조건 포함, ablation 제외)의 train 파일럿 실행 기록과 확정한 실행 행렬이 있다
- WHEN 본 실험을 시작하기 전에 비용을 추정한다
- THEN 조건·모델별 사진당 토큰·시간과 200장 기준 총량 및 단가 기준일을 기록하고, 로컬 모델은 GPU 점유 시간을, API 모델은 비용을 따로 보고하며 사용자 승인 전에는 본 실행을 시작하지 않으며 ablation의 비용은 ablation 단계에서 따로 추정·승인한다(2026-11-22 사용자 결정)

### Requirement: ExperimentSchedulePriority
작업 체계는 SHALL 발표·최종 보고 일정에 맞춘 작업 우선순위를 사용자 결정(2026-11-22)으로 기록하고, 핵심인 agent-base ± OCR-ACI 짝 비교(로컬 주 모델)와 RQ2를 우선 지키며, 일반화 확인(OpenHands·smolagents)·추가 모델·AgenticIR 재구현을 축소 후보로 두고 축소한 실험을 결과와 한계에 반영한다.

#### Scenario: 일정 안에 끝나지 않는 범위
- GIVEN 제출 제안서의 계획 일정(12/1 발표, 12/3 23:59 최종 보고)과 남은 구현·실험 작업이 있다
- WHEN 일정 안에 모든 실험을 마칠 수 없다고 판단한다
- THEN 기록된 축소 후보를 사용자에게 알리고 판단을 받으며 축소한 조건을 수행한 것처럼 보고하지 않는다

#### Scenario: 축소 판단일 지정
- GIVEN 축소 판단일과 발표 수치 확정일은 사용자가 나중에 정하도록 남겨 두었다(2026-11-22 사용자 결정)
- WHEN 축소 여부를 판단할 시점이 된다
- THEN 사용자가 지정한 판단일 전에는 축소를 확정하지 않되 현재 범위의 후보 실험은 계속 진행하고, 발표 수치는 사용자가 지정한 확정일 기준으로 고정한다

#### Scenario: 축소 후 요구사항 정합성
- GIVEN 사용자가 여러 LLM·프레임워크·ablation·엔진 중 일부를 축소하기로 결정했다
- WHEN 실행 행렬과 문서를 갱신한다
- THEN 바뀌는 요구사항과 충족하지 못한 범위를 proposal·spec·tasks에 기록하고 축소한 실행을 원래 요구사항의 완료로 처리하지 않는다

### Requirement: ExperimentFailureAnalysis
실패 분석은 SHALL 무처리보다 정확도가 악화된 사례를 적용 필터·판단 신호 이력으로 분석하고, 선택한 사례에는 연구자가 사진을 보고 판단한 열화 특성을 정성 관찰로 붙인다. B-MOD에 열화 유형 라벨이 없으므로 열화 유형별 집계 수치는 내지 않으며, OCR 엔진은 EasyOCR 하나만 다룬다(2026-11-23 사용자 결정).

#### Scenario: 성능 악화 원인 확인
- GIVEN 무처리보다 오류가 늘어난 이미지와 전처리·점수 이력이 있다
- WHEN 실패 사례를 정리한다
- THEN 적용 필터·판단 신호와 실제 오류의 관계를 근거로 한계를 설명하고, 선택 사례의 열화 특성은 연구자 판단에 따른 정성 관찰임을 밝힌다

### Requirement: ExperimentHeldOutEvaluation
실험 절차는 SHALL B-MOD valid를 테스트 전용으로 유지하고 별도 검증에서 설정을 확정하며 작은 예비 결과와 본 실험 결과를 구분한다.

#### Scenario: 본 실험 설정 확정
- GIVEN B-MOD valid와 원본이 분리된 검증 데이터가 있다
- WHEN 전처리·판단 신호·에이전트 설정과 지침·프롬프트를 선택한다
- THEN 검증 평가만 사용하여 설정을 고정한 뒤 테스트를 수행한다

#### Scenario: 예비 결과 인용
- GIVEN valid easy 일부 255줄의 무처리 예비 결과를 인용한다
- WHEN 결과 문서나 보고서를 작성한다
- THEN EasyOCR CER 24.1%·WER 51.3%를 작은 표본의 예비치로 표시하고 Tesseract CER 37.0%·WER 43.8%는 실험 범위 제외에 따라 기록으로만 남기며 둘 다 본 실험 성능으로 일반화하지 않는다


### Requirement: ExperimentEngineScope
실험 계획은 SHALL EasyOCR를 실험의 유일한 OCR 엔진으로 적용하고 Tesseract는 실험 범위에서 제외하며 결과를 엔진별로 구분한다.

#### Scenario: 확정 엔진과 제외 범위 구분
- GIVEN 주 비교표는 EasyOCR로 확정되었고 Tesseract는 실험 범위에서 제외한다는 사용자 결정(2026-11-21)이 있다
- WHEN 엔진별 실험 범위와 예산을 확정한다
- THEN 모든 주 비교표·ablation·여러 LLM 실행을 EasyOCR로 수행하고 Tesseract 의존 실행은 하지 않으며 기존 Tesseract 결과는 기록으로만 남기고 contract C3에 따라 설정과 결과를 엔진별로 구분한다

### Requirement: ExperimentManifestMigration
실험 실행 체계는 SHALL B-MOD valid 공통 사진 200장·seed 0·1회 실행, EasyOCR 주 비교표의 비에이전트·AgenticIR(재구현)·agent-base 에이전트 ± OCR-ACI·OpenHands와 smolagents 각각 ± OCR-ACI, 여러 LLM과 네 ablation을 표현하고 실행 식별자에 맞춰 재개를 판정한다.

#### Scenario: 공통 대상과 독립 실행 경로
- GIVEN 관련 사용자 결정과 공통 인터페이스 및 고정한 검증 설정이 있다
- WHEN 실험 설정을 개편하고 실행 또는 재개한다
- THEN 주 비교표·ablation은 같은 200장 ID 목록을 쓰고 Oracle 부분집합은 별도로 표시하며 조건·모델·엔진·실행 회차·설정별 경로와 식별자로 완료를 확인해 다른 실행의 metrics.json만으로 건너뛰지 않는다

### Requirement: ExperimentAnalysisMigration
실험 분석기는 SHALL 개편된 기록에서 report·failures·rq2를 생성하고 턴·캐시 포함 토큰·시간·호출 수·제출 완료율·사진 단위 paired 검정과 실패 과제의 누락을 집계한다.

#### Scenario: 새 실행 기록의 분석
- GIVEN 성공·실패·미제출·시간 또는 턴 초과 과제를 포함한 공통 사진 집합의 실행 기록이 있다
- WHEN 보고서·실패 분석·고정 신호 RQ2 분석을 수행한다
- THEN 실패 과제도 분모·삭제 오류·비용에 포함하고 같은 사진끼리 대응해 비교하며 조건·모델·엔진과 subset·seed 및 검정 방법을 구분 보고한다

### Requirement: ExperimentWorkstreamHandoff
작업 체계는 SHALL 작업 묶음마다 입력·선행 결정·담당 파일·산출물·검증·완료 조건을 정하고 같은 파일의 동시 수정과 미확정 경계에 의존한 실행을 막는다.

#### Scenario: 병렬 작업 배정과 정지
- GIVEN W0–W6의 담당 경계와 공통 API 인계 기록이 있다
- WHEN 여러 담당자가 작업하거나 예상과 다른 출력·미정 사항 충돌을 만난다
- THEN 결정과 검증이 끝난 독립 작업만 진행하고 같은 파일은 한 담당자만 수정하며 충돌한 의존 작업은 중지·보고 후 경계를 갱신해 재개한다

### Requirement: ExperimentIntegrationVerification
통합 검증은 SHALL 기존 단위 테스트와 새 ACI·런타임·실험 경계 검증 및 실제 실행 점검을 구분해 수행하고 명령·결과·산출물과 미검증 범위를 남긴다.

#### Scenario: 완료 판정의 검증 근거
- GIVEN 해당 작업의 구현과 실제 존재하는 테스트 경로 및 실행 입력이 준비되어 있다
- WHEN 작업 완료와 전체 통합을 판정한다
- THEN 테스트 수집을 테스트 통과로 보지 않고 단위 테스트·실제 이미지 전달·제출 실패 처리·공통 OCR·DocRes 및 AgenticIR 추론을 각각 검증해 결과와 미완료 사유를 기록한다
