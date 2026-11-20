### Requirement: EvaluationBmodPreparation
B-MOD 준비기는 SHALL 모든 split·난이도 목록과 요청한 split의 줄 이미지를 zip에서 추출하고 새로 추출한 이미지 수를 반환한다.

#### Scenario: 필요한 이미지 추출
- GIVEN 9개 목록과 줄 이미지를 포함한 b-mod_lines.zip이 있다
- WHEN valid split의 준비를 실행한다
- THEN 모든 목록과 valid의 줄 이미지를 추출하고 이미 존재하는 이미지는 다시 추출한 수에 포함하지 않는다

### Requirement: EvaluationBmodRecords
B-MOD 로더는 SHALL train/valid/test의 easy/medium/hard 목록에서 줄 ID·난이도·전사를 읽고 같은 촬영 사진의 줄을 그룹화한다.

#### Scenario: 목록 파싱과 사진 그룹화
- GIVEN 첫 공백으로 구분된 파일명·전사 행과 파일명만 있는 행이 있다
- WHEN 목록을 읽어 사진별로 묶는다
- THEN 빈 행은 제외하고 구분자 뒤 전사는 그대로 보존하며 구분자 없는 전사는 None으로 두고 .jpg_rec_ 앞부분이 같은 줄을 한 그룹으로 반환한다

#### Scenario: 지원하지 않는 split
- GIVEN 로더가 train/valid/test를 지원한다
- WHEN 다른 이름의 split을 요청한다
- THEN 로더는 ValueError를 발생시킨다

### Requirement: EvaluationPhotoSampling
평가 표본 선택기는 SHALL 사진 수 제한과 seed가 주어지면 사진 단위로 재현 가능한 부분집합을 선택하고 그 사진에 속한 입력 줄을 모두 보존한다.

#### Scenario: 사진 단위 부분집합 선택
- GIVEN 같은 줄 목록과 같은 seed 및 양의 사진 수 제한이 있다
- WHEN 표본 선택을 반복한다
- THEN 같은 사진 집합을 선택하고 선택된 사진의 입력 줄을 일부만 제외하지 않는다

#### Scenario: 제한 없는 실행
- GIVEN 사진 수 제한이 지정되지 않았다
- WHEN 평가 대상 줄을 선택한다
- THEN 입력 줄 목록 전체를 반환한다

### Requirement: EvaluationTextNormalization
지표 계산기는 SHALL 앞뒤 공백 제거와 연속 공백 축약만 수행하고 대소문자·문장부호를 보존한다.

#### Scenario: 공백만 정규화
- GIVEN 정답 또는 예측이 앞뒤 공백과 연속 공백을 포함한다
- WHEN 줄 점수를 계산한다
- THEN 공백을 정리한 문자열을 사용하고 대소문자나 문장부호 차이는 오류 계산에 남긴다

### Requirement: EvaluationCorpusMetrics
지표 계산기는 SHALL contract C6에 따라 줄별 문자·단어 Levenshtein 오류 수를 합산한 뒤 전체 정답 문자·단어 수로 나누어 난이도별 및 전체 CER/WER과 집계 수를 반환하며 평가 방법을 B-MOD 공식 절차와 동일하다고 설명하지 않는다.

#### Scenario: 전체 정답 수로 집계
- GIVEN 길이가 다른 정답 줄과 예측이 여러 난이도에 있다
- WHEN 코퍼스를 채점한다
- THEN 줄별 오류율을 평균하지 않고 난이도별 및 all에 줄 수·오류 수·정답 수·CER/WER·누락 수를 반환한다

#### Scenario: 공백과 빈 분모 처리
- GIVEN 정규화된 정답에 단어 사이 공백이 있고 일부 집계의 정답 문자 또는 단어 수가 0이다
- WHEN 문자와 단어 지표를 계산한다
- THEN 문자는 단어 사이 공백을 포함하고 단어는 공백 분할하며 분모가 0인 비율은 0.0으로 반환한다

#### Scenario: Levenshtein 대체 구현
- GIVEN rapidfuzz를 사용할 수 없는 환경이다
- WHEN 편집 거리를 계산한다
- THEN 동적 계획법으로 동일한 Levenshtein 거리를 계산한다

#### Scenario: 지표와 평가 절차의 출처 구분
- GIVEN CER/WER 지표와 contract C6의 자체 평가 정의를 사용한다
- WHEN 지표 모듈 설명을 작성한다
- THEN B-MOD는 지표 참고로 구분하고 공식 평가 절차 전체를 따르는 것으로 표기하지 않는다

### Requirement: EvaluationMissingPredictions
지표 계산기는 SHALL 예측 키가 없는 줄을 빈 문자열로 채점하고 누락 수에 포함하며 키가 있는 빈 출력과 구분한다.

#### Scenario: 누락 예측의 삭제 오류
- GIVEN 정답이 비어 있지 않은 줄의 예측 키가 없다
- WHEN 전체 코퍼스를 채점한다
- THEN 해당 줄을 제외하지 않고 전체 삭제 오류와 n_missing 증가를 반영한다

#### Scenario: OCR이 빈 문자열을 반환
- GIVEN 예측 키는 있지만 그 값이 빈 문자열이다
- WHEN 해당 줄을 채점한다
- THEN 정답에 대한 삭제 오류는 반영하고 n_missing은 늘리지 않는다

### Requirement: EvaluationEasyOcrAdapter
EasyOCR 어댑터는 SHALL 영어 줄 이미지 전체를 검출 없이 한 수평 상자로 인식하고 연결한 텍스트와 인식 항목별 신뢰도를 반환한다.

#### Scenario: 줄 전체 인식
- GIVEN B-MOD 줄 이미지와 기본 EasyOCR 어댑터가 있다
- WHEN OCR을 실행한다
- THEN 영어 Reader와 기본 GPU 설정을 사용하고 컬러 입력은 회색조로 변환하여 CRAFT 검출 없이 recognize를 호출한다

### Requirement: EvaluationTesseractAdapter
Tesseract 어댑터는 SHALL 기본 eng·psm 7 설정으로 비어 있지 않고 신뢰도가 음수가 아닌 단어를 연결하며 신뢰도를 100으로 나누어 반환한다.

#### Scenario: 실행 파일 선택과 줄 인식
- GIVEN 생성자 cmd, TESSERACT_CMD, 프로젝트 바이너리, PATH 중 사용 가능한 경로가 있다
- WHEN Tesseract 어댑터를 생성해 줄을 인식한다
- THEN 명시된 우선순위대로 실행 파일을 선택하고 단일 줄 모드의 텍스트와 단어 신뢰도를 반환한다

#### Scenario: 실행 파일이 없는 환경
- GIVEN 명시된 경로와 프로젝트 경로 및 PATH에서 실행 파일을 찾지 못한다
- WHEN Tesseract 어댑터를 생성한다
- THEN 실행 파일을 찾을 수 없다는 RuntimeError를 발생시킨다

### Requirement: EvaluationConfidenceOutput
OCR 결과 객체는 SHALL 텍스트와 신뢰도 목록을 제공하고 평균 신뢰도를 목록의 산술평균으로 계산하되 목록이 비면 0.0을 반환한다.

#### Scenario: 신뢰도가 없는 출력
- GIVEN OCR 결과 객체의 신뢰도 목록이 비어 있다
- WHEN 평균 신뢰도를 조회한다
- THEN 0.0을 반환한다

### Requirement: EvaluationRunArtifacts
평가 실행기는 SHALL 기본 valid·easyocr·none 설정을 제공하고 정답이 있는 선택 줄을 평가하여 predictions.txt·lines.jsonl·metrics.json을 저장한다.

#### Scenario: 무처리 평가 저장
- GIVEN 정답과 이미지가 있는 선택 줄 및 출력 경로가 있다
- WHEN run을 실행한다
- THEN 파일명·전사 형식 예측, 줄별 정답·예측·신뢰도·오류, 난이도별·전체 지표와 실행 메타데이터를 저장한다

#### Scenario: 이미지를 읽지 못한 줄
- GIVEN 평가 목록에 이미지 로딩이 실패하는 줄이 있다
- WHEN run을 실행한다
- THEN 그 줄의 OCR과 줄별 파일 기록을 건너뛰되 최종 지표에는 누락 예측의 삭제 오류로 포함한다

#### Scenario: 비공개 정답 split 실행 차단
- GIVEN 선택 줄 중 전사가 None인 줄이 있다
- WHEN run을 실행한다
- THEN OCR 실행 전에 공식 평가 서버 사용을 안내하고 중단한다

#### Scenario: 예측 파일 형식 설명
- GIVEN predictions.txt가 줄마다 파일명과 전사를 저장한다
- WHEN 실행기와 저장 형식의 설명을 작성한다
- THEN filename transcription per line으로 설명하고 B-MOD 공식 제출 형식이라는 근거 없는 주장을 하지 않는다

### Requirement: EvaluationPredictionScoring
재채점기는 SHALL 정답이 있는 split의 파일명·전사 형식 예측을 읽어 기본적으로 전체 줄을 채점하고 선택적으로 예측에 있는 줄만 채점하거나 JSON을 저장한다.

#### Scenario: 전체 split 재채점
- GIVEN 정답이 있는 split과 일부 예측이 없는 예측 파일이 있다
- WHEN only-predicted 없이 score를 실행한다
- THEN 전체 split을 채점하고 누락된 예측을 삭제 오류에 포함한다

#### Scenario: 부분 실행 재채점
- GIVEN 부분 실행의 예측 파일이 있다
- WHEN only-predicted와 JSON 출력 경로를 지정한다
- THEN 예측 키가 있는 줄만 채점하여 해당 부분집합의 지표를 저장한다

### Requirement: EvaluationSyntheticDataset
합성 세트 파이프라인은 SHALL arXiv 본문 줄 텍스트·좌표와 Augraphy 열화 이미지를 구성·로딩하고 원본 단위 분리 및 줄 대응을 통해 같은 CER/WER 평가에 연결한다.

#### Scenario: 합성 줄 평가 구성
- GIVEN 정답 텍스트와 좌표를 확보할 수 있는 arXiv PDF가 있다
- WHEN 렌더링과 열화 합성 및 평가 세트 구성을 수행한다
- THEN 수식·표·캡션을 제외한 본문을 사용하고 같은 원본과 열화 변형을 검증·테스트에 나누어 넣지 않으며 OCR 결과를 정답 줄에 대응시킨다


### Requirement: EvaluationSyntheticScope
합성 세트 작업은 SHALL 이번 연구의 생성 여부를 사용자 결정으로 기록하고 포함 결정 후에만 의존 구현을 시작하며 제외 결정 시 기존 요구사항과 보고 범위의 정합성을 명시한다.

#### Scenario: 합성 세트 범위 결정 대기
- GIVEN 이번 연구의 합성 세트 생성 여부는 사용자 결정 필요이다
- WHEN 합성 세트 작업을 배정한다
- THEN 결정 전에는 생성·평가를 시작하지 않고 포함 시 원본 단위 분리와 평가 계획을 확정하며 제외 시 기존 합성 요구를 충족으로 표시하지 않고 RQ1 보고 범위와 미충족 항목을 정리한다
