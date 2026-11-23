# SDD 문서 진입점 v0.6

이 문서는 「OCR을 위한 에이전트 기반 적응형 전처리」의 요구사항과 구현 상태를 연결한다. 기준일은 2026-11-20이며 2026-11-23 결정·W0 결과까지 반영했다. 제안 에이전트 PreOCR-agent(agent-base 에이전트 + OCR-ACI)가 고정 OCR 앞에서 사진별 공간 필터를 선택하고, 정답 없이 얻는 판단 신호로 결과를 유지하거나 복구하는 시스템을 다룬다. OpenHands·smolagents + OCR-ACI는 같은 ACI의 일반화 확인 행이다.

## 읽는 순서

1. [contract.md](contract.md): 연구 전체에서 유지할 상위 계약. 최초 작성 후 FROZEN이다.
2. [proposal.md](proposal.md): 연구 목적, 제안서 이후 변경 이유와 변경이력.
3. [docs-rules.md](docs-rules.md): 문서를 어디에 쓰고 어떻게 연결할지 정한 규칙.
4. [capability별 spec.md](#capability와-의존관계): 시스템이 충족할 요구사항과 시나리오.
5. [design.md](design.md): 여러 capability에 걸친 기술 결정과 미정 사항.
6. [tasks.md](tasks.md): 전체 체크리스트와 병렬 작업 계획(W0–W6). 작업 배정은 이 문서에서 시작한다.

## capability와 의존관계

| 순서 | capability | 내용 | 직접 의존 |
| --- | --- | --- | --- |
| 1 | [evaluation](specs/evaluation/spec.md) | B-MOD(합성 세트는 범위 제외), OCR 엔진, CER/WER | 없음 |
| 2 | [filter-tools](specs/filter-tools/spec.md) | 공간 필터와 조합 제약 | evaluation |
| 3 | [judgment-signals](specs/judgment-signals/spec.md) | OCR 신뢰도와 사전 단어 비율 | filter-tools |
| 4 | [ocr-aci](specs/ocr-aci/spec.md) | agent-base·OpenHands·smolagents 공용 OCR-ACI 도구·지침·가드레일, 프레임워크 연동 | evaluation, filter-tools, judgment-signals |
| 5 | [baselines](specs/baselines/spec.md) | 무처리, 고정 파이프라인, Bui 등, DocRes, AgenticIR 재구현, 별도 Oracle 상한 | evaluation, filter-tools |
| 6 | [experiments](specs/experiments/spec.md) | RQ1/RQ2, EasyOCR·1회 실행 주 비교표, agent-base 제안 짝 비교, OpenHands·smolagents 일반화 확인 짝, 여러 LLM·ablation, 비용·실패 분석 | 앞의 모든 capability |
| 7 | [deliverables](specs/deliverables/spec.md) | 관찰·원칙·구현·실험을 연결한 논문과 프로젝트 발표 pptx | experiments |

기능 의존에 따른 구현·작성 순서는 evaluation → filter-tools → judgment-signals → ocr-aci → baselines → experiments → deliverables이다. 실제 착수는 W0의 선행 검증·해당 사용자 결정·공통 API 확정 후 W1·W2·W3 등을 나눠 진행한다. baselines는 evaluation과 filter-tools만 갖추면 별도로 진행할 수 있다.

## 현재 상태와 근거

평가 도구(합성 열화 세트 제외), 필터·판단 신호, 기존 자체 루프 에이전트, 비교군과 실험 실행·분석 도구가 구현되어 있다. 자체 루프의 게이트웨이 경유 Gemini train 예비 실행 기록이 있으나, agent-base·OpenHands·smolagents에 붙일 OCR-ACI와 AgenticIR 재구현은 미구현이며 ACI 없는 agent-base 에이전트 파일럿·여러 LLM·에이전트 짝 비교·새 ablation과 본 실험은 수행 전이다. DocRes의 본 실험 추론도 수행 전이다. 합성 열화 세트는 만들지 않는다. 완료 여부는 [tasks.md](tasks.md), 예비 결과의 범위는 [proposal.md](proposal.md#현재-확인된-결과와-한계)에서 구분한다.

코드 구조는 [design.md 0절](design.md#0-코드-구조)에 있다. 현재 코드 근거는 [bmod.py](../preocragent/environment/bmod.py), [engines.py](../preocragent/environment/engines.py), [filters.py](../preocragent/tools/filters.py), [agent/](../preocragent/agent/), [evaluate.py](../preocragent/run/evaluate.py), [metrics.py](../preocragent/run/metrics.py)와 [tests/](../tests/)이다.

연구 내용의 원문은 제안서 docx(2026-10-13 제출본에 B-MOD 반영)이며, 저장소에는 포함하지 않는다.


## 작업을 맡기 전

[design.md 7절](design.md#7-미정-사항)의 사용자 결정과 [9절](design.md#9-작업-간-인터페이스와-검증-인계)의 API 인계 상태를 확인한 뒤 tasks의 파일 소유권·완료 조건을 따른다. 이미지 전달은 W0 검증(2026-11-22, design 9절)에서 세 프레임워크의 시작 메시지 첨부 경로가 모델 요청에 이미지를 넣는 것을 확인했으며, 자체 루프의 비전 지원으로 대체 확인하지 않는다. 실패 유형·원칙은 파일럿 전의 후보이다.

로컬 references/ 폴더(저장소 미포함)는 이전 논문·포스터 참고용이며 git에 커밋하지 않는다. 문서에서 이 폴더의 파일 링크를 배포하지 않는다.
