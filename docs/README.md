# SDD 문서 진입점 v0.2

이 문서는 「OCR을 위한 에이전트 기반 적응형 전처리」의 요구사항과 구현 상태를 연결한다. 기준일은 2026-10-30이다. 고정 OCR 앞에서 이미지별 공간 필터를 선택하고, 정답 없이 얻는 OCR 판단 신호로 결과를 유지하거나 복구하는 시스템을 다룬다.

## 읽는 순서

1. [contract.md](contract.md): 연구 전체에서 유지할 상위 계약. 최초 작성 후 FROZEN이다.
2. [proposal.md](proposal.md): 연구 목적, 제안서 이후 변경 이유와 변경이력.
3. [docs-rules.md](docs-rules.md): 문서를 어디에 쓰고 어떻게 연결할지 정한 규칙.
4. [capability별 spec.md](#capability와-의존관계): 시스템이 충족할 요구사항과 시나리오.
5. [design.md](design.md): 여러 capability에 걸친 기술 결정과 미정 사항.
6. [tasks.md](tasks.md): 요구사항 이름을 근거로 연결한 전체 구현 체크리스트.

## capability와 의존관계

| 순서 | capability | 내용 | 직접 의존 |
| --- | --- | --- | --- |
| 1 | [evaluation](specs/evaluation/spec.md) | B-MOD·합성 세트, OCR 엔진, CER/WER | 없음 |
| 2 | [filter-tools](specs/filter-tools/spec.md) | 공간 필터와 조합 제약 | evaluation |
| 3 | [judgment-signals](specs/judgment-signals/spec.md) | OCR 신뢰도와 사전 단어 비율 | filter-tools |
| 4 | [vlm-agent](specs/vlm-agent/spec.md) | 계획, 실행, 판단 신호 기반 rollback, 종료 | judgment-signals |
| 5 | [baselines](specs/baselines/spec.md) | 무처리, 고정 파이프라인, Bui 등, DocRes, Oracle | evaluation, filter-tools |
| 6 | [experiments](specs/experiments/spec.md) | RQ1/RQ2, ablation, 비용, 실패 분석 | 앞의 모든 capability |

주 구현 순서는 evaluation → filter-tools → judgment-signals → vlm-agent → baselines → experiments이다. baselines는 evaluation과 filter-tools만 갖추면 별도로 진행할 수 있다.

## 현재 상태와 근거

합성 열화 세트를 뺀 평가 도구, 필터 도구 모음, 판단 신호와 보정 절차, VLM 에이전트, 비교군(무처리·고정 파이프라인·Bui 등·DocRes·Oracle), 실험 실행·분석 도구가 구현되어 있다. 에이전트는 실제 Gemini 호출로, DocRes는 실제 추론으로 아직 실행하지 않았다. 합성 열화 세트와 본 실험은 아직 수행 전이다. spec은 목표 요구사항도 포함하며, 완료 여부는 tasks에서 구분한다.

코드 구조는 [design.md 0절](design.md#0-코드-구조)에 있다. 현재 코드 근거는 [bmod.py](../ocragent/environment/bmod.py), [engines.py](../ocragent/environment/engines.py), [filters.py](../ocragent/tools/filters.py), [agent/](../ocragent/agent/), [evaluate.py](../ocragent/run/evaluate.py), [metrics.py](../ocragent/run/metrics.py)와 [tests/](../tests/)이다.

연구 내용의 원문은 제안서 docx(2026-10-13 제출본에 B-MOD 반영)이며, 저장소에는 포함하지 않는다.
