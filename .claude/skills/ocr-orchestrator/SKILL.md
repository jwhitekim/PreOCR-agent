---
name: ocr-orchestrator
description: "PreOCR-agent의 남은 구현(W1 OCR-ACI 도구, W2 OpenHands·smolagents·agent-base 런타임·실행기, W3 실험·평가 도구, W4 AgenticIR 재구현 등 비교군)을 여러 에이전트로 병렬 진행하고 QA 검증까지 조율한다. '에이전트 돌려서 구현해줘', '병렬로 끝내줘', 'W1~W4 진행', '하네스 실행' 같은 요청에 사용한다. 'W2만 다시', '결함 수정 재실행', '이전 결과 이어서', '보완', '업데이트' 같은 후속 요청에도 사용한다. 문서 작성만 하거나 W5(합성 세트)·W6(논문·발표)는 이 스킬의 범위가 아니다."
---

# PreOCR-agent 구현 오케스트레이터

## 실행 모드: 혼합

| 단계 | 실행 모드 | 이유 |
| --- | --- | --- |
| 0~1 선행 관문(W0) | 리더 직접 | 사용자 결정과 docs 단일 작성은 리더만 한다 |
| 2~3 병렬 구현 | 지속형 에이전트 협업 | W1·W2·W3이 공통 경계를 두고 질문·수정을 주고받아야 한다 |
| 4 항목별 검증 | 지속형(ocr-qa) | 같은 검증자가 이전 결함을 기억하고 재검증한다 |
| 5 통합 | 리더 직접 | 전체 회귀·docs 반영·커밋 |

리더는 메인 세션이다. 명시적 팀 객체는 만들지 않는다.

## 에이전트 구성

| 이름 | `subagent_type` | 묶음 | 따르는 스킬 | 모델 |
| --- | --- | --- | --- | --- |
| aci-tools | aci-tools-dev | W1 | ocr-workstream-protocol | opus |
| runtime | runtime-dev | W2 | ocr-workstream-protocol | opus |
| experiment | experiment-dev | W3 | ocr-workstream-protocol | opus |
| baseline | baseline-dev | W4 | ocr-workstream-protocol | opus |
| qa | ocr-qa | 검증 | ocr-qa-check | opus |

모델 지정이 적용되려면 프로젝트 `.claude/settings.json`의 `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=0`이 세션 시작 때 읽혀야 한다. 첫 실행에서 에이전트의 실제 모델을 확인하고, Haiku로 돌고 있으면 멈추고 사용자에게 알린다.

## 0단계: 기존 작업 확인

- `_workspace/`가 없으면 처음 실행이다. 1단계로 간다.
- `_workspace/`가 있고 특정 묶음만 다시 해 달라는 요청이면 그 묶음 에이전트만 실행하고, 이전 보고 `_workspace/<W번호>_*.md`와 QA 판정을 프롬프트에 넘긴다.
- 새 입력(사용자 결정 변경, design 9절 개정)이 있으면 `_workspace/`를 `_workspace_<YYYYMMDD-HHMM>/`로 옮기고 처음부터 실행한다.

## 1단계: 선행 관문 (리더, W0)

아래가 모두 채워지기 전에는 W1·W2·W3을 실행하지 않는다. 경계가 비어 있는 채로 병렬 구현하면 묶음끼리 서로 다른 스키마를 만든다.

1. `docs/tasks.md` 「선행 검증·결정 체크리스트」를 읽고 `[ ]` 항목을 확인한다.
2. 사용자 결정 가운데 이번 실행에 필요한 것이 비어 있으면 사용자에게 묻는다. 추측해 채우지 않는다.
3. 이미지 전달 검증(AciVisionDeliveryValidation)을 `ocr-vision-check` 스킬 절차로 리더가 train 1장으로 OpenHands·smolagents·agent-base 각각 수행하고 결과를 design에 기록한다. 비교 대상(OpenHands·smolagents)이 실패하면 그 프레임워크의 W2 실행기 작업만 보류하고 사용자에게 보고한다. 제안 에이전트 기반인 agent-base가 실패하면 W1·W2를 실행하지 않고 사용자에게 보고한다.
4. design 9절 공통 경계를 확정해 적는다.
5. docs 변경을 커밋한다(사용자가 커밋을 허락한 경우). 에이전트들은 커밋된 docs를 기준으로 일한다.

AgenticIR은 공개 코드를 쓰지 않고 논문 설명에 따라 재구현하기로 정해졌으므로(결정 11) 기존 대기 없이 baseline에 맡긴다.

예외: W4(DocRes 점검, EasyOCR 범위의 AgenticIR 재구현)와 W3의 구조·테스트 작성 중 9절에 의존하지 않는 항목은 관문 전에도 실행할 수 있다. 이때는 해당 항목만 지정해서 맡긴다.

## 2단계: 에이전트 실행과 작업 등록

1. 한 메시지에서 필요한 에이전트를 병렬로 실행한다. 프롬프트에는 다음을 넣는다.
   - 맡을 `docs/tasks.md` 항목 문구(근거 Requirement 포함). 한 에이전트당 3~6개. `W2·W3:`처럼 공동 항목은 누가 어느 부분을 맡는지 나눠 적는다.
   - runtime은 OpenHands·smolagents·agent-base를 모두 맡아 항목이 많다. OpenHands 항목을 먼저 주고, 통과 후 나머지(smolagents, agent-base) 항목을 준다.
   - 소유 파일 경계(tasks.md 표의 해당 행)와 이번에 이관한 추가 파일
   - 비용 실행 한도(예: "OpenHands 실행은 train 1장까지")
   - 보고 형식은 `ocr-workstream-protocol` 6절
2. qa는 처음부터 실행해 두고 대기시킨다.
3. 공유 작업 목록에 항목을 등록하고 의존 관계를 적는다. 예: W2 제출 수집 → W3 집계 통합. TaskCreate를 쓸 수 없으면 `_workspace/tasks_status.md`에 표로 관리한다.
4. 각 에이전트의 첫 보고에서 실제 사용 가능 도구와 모델을 확인한다.

## 3단계: 협업 조율

- 경계 질문이 오면 리더가 답하거나 해당 묶음에 중계한다. 경계를 바꿔야 하면 의존 작업을 멈추게 하고 design 9절을 리더가 고친 뒤 관련 에이전트 모두에게 알린다.
- 소유권 이관 요청은 리더가 판단해 한 묶음에만 준다. 같은 파일을 두 에이전트가 동시에 고치지 않게 한다.
- 문서 변경 제안은 리더가 모아 docs에 반영한다.
- 비용이 드는 실행 승인 요청은 사용자 결정 범위(LLM 목록, 엔진 범위)와 맞는지 확인한 뒤 승인한다.

## 4단계: 항목별 검증

- 에이전트가 항목 완료를 보고하면 즉시 qa에게 대상 묶음·항목·변경 파일을 보낸다.
- 판정이 `결함`이면 해당 에이전트에게 판정 원문을 전달해 고치게 하고, 고친 뒤 qa에게 재검증을 맡긴다. 같은 결함이 두 번 반복되면 리더가 원인을 직접 본다.
- `미검증`은 이유를 기록하고 통합 단계에서 처리할지 정한다.
- 통과한 항목만 리더가 `docs/tasks.md`에서 `[x]`로 바꾼다.

## 5단계: 통합과 마무리

1. 전체 회귀 `.venv/bin/python -m pytest tests/ -q`를 리더가 직접 실행한다.
2. W1·W2·W3이 모두 통과했으면 train 1장으로 OpenHands·smolagents·agent-base 각각 ACI 없는 행과 + OCR-ACI 행, AgenticIR 재구현을 끝까지 한 번 실행해 실행 기록이 W3 주 비교표 집계까지 이어지는지 확인한다.
3. 형식 검사 `bash ~/.claude/plugins/marketplaces/jwhitekim-tools/skills/spec-docs/scripts/check-spec.sh docs/`.
4. 사용자에게 완료 항목, QA 판정, 미검증 항목, 남은 사용자 결정을 보고한다. 커밋은 사용자가 요청할 때 한다.
5. `_workspace/`는 사후 확인을 위해 남긴다.

200장 본 실험은 이 스킬의 자동 범위가 아니다. 통합 후 experiment가 train 파일럿 실측으로 낸 비용 추정을 사용자에게 보고하고, 일정 기준 우선순위·축소 범위와 함께 승인받은 범위만 별도로 실행한다. 공통 과제문·OCR-ACI 지침은 그 전에 버전을 고정한다.

## 데이터 전달

| 방법 | 용도 |
| --- | --- |
| SendMessage | 작업 지시, 경계 질문, QA 판정 전달 |
| 공유 작업 목록 또는 `_workspace/tasks_status.md` | 항목 상태와 의존 관계 |
| `_workspace/<W번호>_<항목>.md` | 긴 완료 보고·QA 판정 |
| `trajectories/<W번호>/` | 실행 기록(명령·설정·입력 ID·결과) |

## 오류 처리

| 상황 | 대응 |
| --- | --- |
| 에이전트가 응답하지 않음 | SendMessage로 상태를 묻고 다시 지시한다. 그래도 실패하면 같은 유형을 새 이름(예: runtime-b)으로 실행하고 이전 보고 경로를 넘긴다. |
| 사용량 한도·인증 만료·권한 거부 | 재시도하지 않는다. 부분 산출물을 직접 확인해 `_workspace/blocked.md`에 기록하고 사용자에게 알린다. 에이전트의 판단은 추측해 채우지 않는다. |
| 에이전트가 경계 밖 파일을 고침 | 해당 변경을 멈추게 하고, 소유 묶음과 충돌 여부를 확인한 뒤 되돌릴지 이관할지 리더가 정한다. |
| 정답 유입 가능성 발견 | 관련 실행을 모두 멈추고 사용자에게 즉시 알린다. 그 기간의 실행 결과는 쓰지 않는다. |
| 절반 넘는 에이전트 실패 | 사용자에게 알리고 계속할지 묻는다. |

## 테스트 시나리오

### 정상 흐름
1. 사용자가 "W1~W4 병렬로 진행해줘"라고 요청한다. design 9절과 비전 검증이 완료돼 있다.
2. 리더가 aci-tools·runtime·experiment·baseline·qa를 한 메시지에서 실행하고 항목을 등록한다.
3. 각 항목 완료 → qa 검증 → 통과 항목 `[x]` 반영. 경계 질문 1건은 리더가 9절을 고쳐 전파한다.
4. 전체 회귀와 train 1장 통합 실행(OpenHands·smolagents·agent-base ± OCR-ACI, AgenticIR)이 통과하고, 리더가 결과를 보고한다.

### 오류 흐름
1. 사용자가 같은 요청을 했지만 design 9절이 "미정"이다.
2. 리더는 1단계에서 멈추고, 비전 전달 검증과 9절 확정을 먼저 수행하거나 필요한 사용자 결정을 묻는다. W1·W2·W3은 실행하지 않는다.
3. W4(AgenticIR 재구현 등)와 9절에 의존하지 않는 W3 항목만 먼저 진행할지 사용자에게 제안한다.
