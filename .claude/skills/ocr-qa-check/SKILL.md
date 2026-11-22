---
name: ocr-qa-check
description: "PreOCR-agent 저장소에서 W1~W4가 완료 보고한 모듈을 검증하는 방법. 테스트 실행, spec Scenario 충족 대조, design 9절 인터페이스 경계 대조(도구 API·제출·실행 기록), 정답 격리(C4)와 공통 OCR(C3) 점검, AgenticIR 공개 코드 미사용과 agent-base 패키지 설치 확인을 할 때 사용한다. 구현 자체는 ocr-workstream-protocol을 따른다."
---

# 모듈 검증 방법

개발 에이전트의 "완료" 보고만으로는 묶음 사이 경계가 맞는지 알 수 없다. 이 저장소에서 가장 비싼 실패는 (1) W1 도구 출력과 W2 실행기 입력이 어긋나거나 두 프레임워크가 서로 다른 조건으로 돌아 200장 실험을 다시 돌리는 것, (2) 정답이 에이전트에 새어 결과를 쓸 수 없게 되는 것이다. 그래서 파일 존재가 아니라 경계와 격리를 본다.

## 언제 검증하나

전체가 끝난 뒤 한 번이 아니라, 묶음이 항목 하나를 완료 보고할 때마다 그 항목을 검증한다. 경계 문제는 일찍 찾을수록 싸다.

## 절차

1. **테스트 실행**: 보고에 적힌 명령과 전체 회귀 `.venv/bin/python -m pytest tests/ -q`를 직접 실행한다. 보고의 통과 수와 실제 결과가 다르면 그 자체로 결함이다.
2. **Scenario 대조**: 근거 Requirement의 각 Scenario(GIVEN/WHEN/THEN)마다 그것을 검증하는 테스트가 있는지 찾는다. 없는 Scenario는 「미검증」으로 적는다.
3. **경계 대조**: `docs/design.md` 9절에 확정된 스키마와 실제 코드를 맞춰 본다.
   - W1 도구의 반환 필드·타입 ↔ W2의 OpenHands·smolagents·agent-base 실행기가 각각 읽는 필드
   - OpenHands·smolagents·agent-base 짝 행이 같은 LLM·temperature 0·최대 턴·웹/MCP 끔·과제문을 쓰고, ACI 유무만 다른지
   - AgenticIR 출력 이미지 ↔ 공통 OCR 입력(줄 대응)
   - W2 실행 기록 필드 ↔ W3 집계가 읽는 필드(조건·모델·엔진·사진·설정 식별자, 종료 상태, 턴, 토큰, 시간, OCR/VLM 호출 수)
   - 생산자와 소비자 양쪽 코드를 모두 열어 대조한다. 한쪽만 보면 불일치를 못 찾는다.
4. **계약 점검**
   - C4 정답 격리: OpenHands·smolagents·agent-base·AgenticIR 실행 환경(Dockerfile, 마운트, 복사 경로, 샌드박스)에 전사 목록·정답·다른 사진·보정 산출물·trajectories가 들어가지 않는지 확인한다. 가능하면 컨테이너 안에서 파일 목록을 실제로 출력해 본다.
   - C3 공통 OCR: AgenticIR을 포함한 모든 행의 채점이 같은 엔진 인스턴스를 거치는지 호출 경로를 따라간다.
   - C6 누락 채점: 미제출·한도 초과가 삭제 오류로 들어가고 제출 완료율이 기록되는지 테스트나 코드로 확인한다.
   - C5: 유지·rollback 로직이 + OCR-ACI 경로에만 있고 ACI 없는 환경의 코드·지침에 없는지 OpenHands·smolagents·agent-base 모두 확인한다. 기존 필터 모음 코드도 ACI 없는 행에 없는지 본다(결정 3).
   - AgenticIR 미사용: 저장소와 실행 환경에 AgenticIR 클론·복사·import가 없는지 grep으로 확인하고, 논문·표 표기가 "재구현"인지 본다(결정 11).
   - agent-base 설치: PreOCR-agent의 의존성 선언으로 설치되고 agent-base 코드가 PreOCR-agent 트리에 복사되지 않았는지 확인한다. `git -C /home/prml/workspace/agent-base status`로 agent-base 저장소를 수정하지 않았는지 본다(결정 9).
5. **소유권 점검**: `git status`와 `git diff --stat`으로 해당 묶음이 자기 경계 밖 파일을 고치지 않았는지 본다.

## 판정과 보고

항목마다 `통과`, `결함`, `미검증` 가운데 하나로 판정한다. 근거 없이 통과로 판정하지 않는다. 확인하지 못한 것은 결함이 아니라 미검증으로 남긴다.

```
대상: <묶음> / <tasks.md 항목>
판정: 통과 | 결함 | 미검증
실행한 명령과 결과: <명령, 통과/실패 수>
결함: <파일:줄, 무엇이 어떤 근거와 어긋나는지, 재현 방법>
미검증: <확인하지 못한 것과 이유>
```

결함은 고치지 않는다. 판정을 리더에게 보내고, 리더가 해당 묶음에 수정을 맡긴다.
