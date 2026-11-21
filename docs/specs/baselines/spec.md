# 비교군 요구사항 v0.4

### Requirement: BaselineUnprocessed
무처리 기준선은 SHALL 입력 이미지를 변경하지 않고 공통 OCR 및 평가 절차에 전달한다.

#### Scenario: 원본 입력 평가
- GIVEN 공통 평가 대상 이미지가 있다
- WHEN 무처리 기준선을 실행한다
- THEN 전처리 없는 OCR 결과를 같은 평가 대상과 지표로 보고한다

### Requirement: BaselineFixedPipeline
고정 파이프라인 기준선은 SHALL 테스트와 분리된 검증셋 평균 CER을 기준으로 설정을 고르고 모든 평가 이미지에 같은 필터 순서와 파라미터를 적용한다.

#### Scenario: 검증 후 고정 적용
- GIVEN 크기 조정 → 이진화 → 노이즈 제거 → 팽창/침식 → 기울기 보정 순서의 고정 파이프라인과 검증셋이 있다
- WHEN 검증셋 평균 CER이 최소인 파라미터를 확정한 뒤 테스트한다
- THEN 이미지별로 설정을 바꾸거나 테스트 정답으로 다시 선택하지 않는다

### Requirement: BaselineBuiSelection
Bui 등 기준선은 SHALL CNN이 이미지별로 공통 필터 목록 중 한 가지를 선택하는 방식을 재구현하여 같은 OCR 평가에 연결한다.

#### Scenario: 단일 전처리 선택
- GIVEN 테스트와 분리하여 준비한 CNN과 공통 필터 목록이 있다
- WHEN 평가 이미지를 처리한다
- THEN CNN이 선택한 한 가지 전처리를 적용하고 테스트 정답 없이 OCR을 수행한다

#### Scenario: Tesseract용 학습과 설정 저장
- GIVEN Tesseract를 평가 범위에 포함하기로 결정했고 테스트와 분리된 train 검증 데이터가 있다
- WHEN Tesseract OCR로 후보 라벨을 생성하고 Bui CNN을 학습한다
- THEN 해당 엔진용 가중치·설정·분할·seed·학습 기록을 저장하고 공통 평가에 로딩되는지 확인한다

### Requirement: BaselineDocResRestoration
DocRes 기준선은 SHALL 공개 코드와 가중치를 사용한 문서 복원 결과를 공통 OCR 평가에 연결하고 사용 버전·가중치·적용 설정을 기록한다.

#### Scenario: 공개 복원 모델 비교
- GIVEN 연구 범위에 맞는 적용 설정과 공개 DocRes 코드·가중치가 준비되어 있다
- WHEN 공통 평가 입력을 복원한다
- THEN 복원 결과를 같은 OCR 설정으로 평가하고 재현에 필요한 적용 정보를 남긴다

#### Scenario: 실제 복원 추론 점검
- GIVEN 공개 DocRes 코드·가중치와 선택 엔진의 설정 및 train 검증 입력이 준비되어 있다
- WHEN 실제 복원과 공통 OCR을 실행한다
- THEN 줄별 출력 대응과 예측·지표·버전·가중치·설정 기록을 확인하고 소스 검사만으로 실제 추론 통과를 대신하지 않는다

### Requirement: BaselineAgenticIr
AgenticIR 비교군은 SHALL 공개 코드를 원 논문 설정으로 실행해 줄 이미지 복원 결과를 공통 OCR로 채점하고 코드 커밋·사용 모델·가중치·설정을 기록하며 실행 중 테스트 정답을 사용하지 않는다.

#### Scenario: 복원 실행과 재현 기록
- GIVEN 공개 AgenticIR 코드와 원 논문 모델·가중치·설정 및 train에서 확인한 줄 이미지 입력 방식이 있다
- WHEN 사진별 복원과 공통 OCR 평가를 수행한다
- THEN 줄별 출력 대응과 코드 커밋·LLM/VLM 버전·도구 가중치·입력 처리·설정을 기록하고 테스트 정답은 실행 환경에서 격리한다

#### Scenario: 원 논문 모델 사용 불가
- GIVEN 원 논문 모델을 게이트웨이 등 실행 환경에서 사용할 수 없다
- WHEN 대체 모델이 필요한 상황을 확인한다
- THEN 사용 불가 근거를 기록하고 사용자 결정 없이 모델을 대체하거나 해당 실행을 원 논문 설정 결과로 보고하지 않는다

### Requirement: BaselineOracleBound
Oracle은 SHALL 테스트 일부에서 정답으로 평가한 탐색 후보 중 최상 조합을 선택하고 해당 탐색 범위 안의 성능 상한으로 보고한다.

#### Scenario: 제한된 탐색의 상한 보고
- GIVEN Oracle 부분집합과 후보 탐색 범위·선택 기준이 확정되어 있다
- WHEN 정답으로 후보들을 평가하여 최상을 선택한다
- THEN 대상·탐색 범위·선택 기준과 결과를 함께 보고하고 그 선택을 에이전트나 일반 기준선의 추론에 전달하지 않는다

### Requirement: BaselineOcrParity
기준선 평가 체계는 SHALL 각 OCR 엔진 안에서 제안 시스템과 모든 비교군에 동일한 OCR 설정·평가 대상을 적용한다.

#### Scenario: 비교군 간 설정 일치
- GIVEN 같은 엔진으로 비교할 제안 시스템과 기준선이 있다
- WHEN 비교 실험을 실행한다
- THEN 전처리 방식의 차이만 반영하고 OCR 모델·설정이나 평가 대상 차이로 결과를 비교하지 않는다
