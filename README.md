# puzzle-solving-agent

불규칙 슬리더링크를 이용해 LLM의 퍼즐 풀이, 가정 수정, 규칙 사용을 관찰하는 실험 프로젝트다.

유일해를 검증한 10면·47면·217면 퍼즐, 정확한 솔버, 풀이 하네스, 숫자-정보/이미지 입력 모드와 행동 리플레이를 포함한다. 모델에는 퍼즐과 조작 도구만 제공하며 정답 채점 정보는 전달하지 않는다.

![47면 퍼즐](larger-puzzle.png)

## 실행

Python 3.10 이상이 필요하다. 이미지 생성 코드는 현재 Windows 폰트를 사용한다.

```sh
python -m pip install -r requirements-harness.txt
python -m unittest discover -s . -p test_harness.py -v
```

OPENAI_API_KEY 환경변수를 설정한 뒤 실행한다. 키를 소스 코드나 저장소에 넣지 않는다. 실제 실행에는 API 사용료가 발생한다.

```sh
# 숫자-정보 모드
python run_harness.py --puzzles larger-results.json --repeats 1

# 두 퍼즐을 숫자-정보 / 이미지 모드로 비교
python run_harness.py --input-modes numeric image --repeats 1 --workers 2 --progress-updates

# 완료된 실행 묶음의 결과 인덱스 생성
python summarize_runs.py runs/<batch-directory>
```

기본 모델은 gpt-6.2-astra, 추론 강도는 high, 회당 생성 예산은 16,384토큰이다. 모델 접근 권한은 사용하는 API 계정에 따라 달라진다. 노트 한도는 고정 o200k_base 인코딩으로 계산하고 API 사용량은 제공자가 보고한 값을 기록한다.

## 풀이 환경

- observe: 전체 보드 또는 지정 면 주변 관찰. 이미지 모드에서는 그림으로 반환한다.
- mark: 여러 변에 선·×·미정을 한꺼번에 표시하고 국소 모순 피드백을 받는다.
- checkpoint / restore: 보드를 저장·복원한다. 노트·대화·소모 예산은 되돌리지 않는다.
- write_notes: 자유 노트를 작성한다.
- submit: 단서와 단일 고리 조건을 검사한다.

--progress-updates는 각 행동 전에 관찰한 단서(Observation), 검증 가능한 근거와 규칙(Basis), 사용한 가정(Assumptions), 접근을 택한 이유(Choice), 다음 행동(Action), 피드백에 따른 판단 변화(Update)를 공개 풀이 기록으로 요청한다. 문장 수 제한 없이 필요한 근거를 작성하며 특정 풀이법은 지정하지 않는다. 모델의 진행 메시지와 API가 제공하는 추론 요약은 별도로 기록한다. 이전 실험은 당시의 네 항목·한 문장 지시를 그대로 보존한다.

서브에이전트도 같은 지시를 받아 매 요청의 progress에 요약을 남긴다. 전체 시야 전환 시 반환되는 solver-instructions.txt를 새 에이전트에게 함께 전달한다. 기존 events.jsonl과 리플레이에서 행동 전 설명, 실제 도구 인수, 결과, 다음 판단을 순서대로 확인할 수 있다. 이것은 모델이 보고한 판단 근거이며 내부 추론의 충실한 복사를 보장하지 않는다. 설명 요청 자체가 풀이와 예산에 영향을 줄 수 있으므로 비교할 두 모델·시야 조건에 동일하게 적용한다. 기존 실험의 누락된 설명은 소급해서 채우지 않는다.

## 예비 결과

- [단계별 크기 확대: 313 → 466 → 703면](experiments/size-ladder-r1/REPORT.md): 변 수에 비례해 시간·요청 예산을 늘리고 매 단계 빈 보드에서 새 에이전트로 비교했다. 세 단계 모두 두 모델이 성공했다. 703면에서 Astra는 88분 18초·254회, Sol은 102분 17초·237회였으며, 전체 1,277개 행동의 공개 근거와 리플레이를 보존했다.
- [빈 보드에서 처음부터: low Astra / Sol 비교](experiments/blank-low-public-r1/REPORT.md): 모든 변 미정·노트 및 제공 체크포인트 없음·이전 기록 미전달을 검사했다. Astra는 21분 22초, Sol은 22분 40초에 모든 선과 X를 정확히 표시하고 성공했다. 두 모델 모두 숫자를 처음 전부 맞춘 상태에서 이미 단일 고리도 완성돼 있었다. 170개 행동의 공개 풀이 기록을 보존했다.

아래 `strategy-comparison-r1`, `propagation-comparison-r1`, `low-public-work-r1`은 **이전 실행의 잘못된 표시가 있는 보드에서 시작한 오답 복구 실험**이다. 빈 보드에서 처음 푸는 능력이나 일반적인 풀이 전략의 비교로 해석하지 않는다. 각 실험의 당시 입력과 행동 기록은 보존한다.

- [low + 행동 전 공개 풀이 기록 비교](experiments/low-public-work-r1/REPORT.md): 두 모델의 추론 강도를 low로 낮추고 문장 수 제한 없이 근거·가정·판단 변경을 기록했다. Astra는 29분 33초 성공, Sol은 모든 변을 표시했지만 고리 4개가 남아 45분 미완성이었다. 154개 행동의 설명·상태 변화·피드백을 보존했다.
- [확정 선·X를 모두 표시한 뒤 구역 이동](experiments/propagation-comparison-r1/REPORT.md): 같은 초기 보드에서 국소 전개 지시를 추가하자 Sol은 23분 1초에 모든 변을 표시하고 성공했고, Astra는 45분 동안 모순을 수정하다 미완성으로 끝났다. 기존 실행·실제 지시 준수 여부와 함께 비교했다.
- [같은 조건의 Astra/Sol 판단·전략 비교](experiments/strategy-comparison-r1/REPORT.md): 둘 다 새 대화와 동일한 오답 보드에서 시작해 Astra 19분 28초, Sol 29분 26초에 해결했다. 행동 전 판단과 실제 피드백을 연결해 기록했다. 두 모델의 단서 최초 충족 시점은 비슷했고, 이후 끝점·고리 연결 과정에서 시간 차이가 커졌다.

217면 숫자 모드의 첫 시행을 총 65,536 생성 토큰까지 재개했지만 완성하지 못했다. 이후 새 시행 하나에 최대 8개 변씩 표시·국소 오류 우선 수정·짧은 진행 메시지 조건을 적용하자 41,543토큰에 해결했다. 꼭짓점 오류 4건은 모두 다음 행동에서 수정했고, 첫 제출에서 빠진 선 하나를 추가한 뒤 두 번째 제출에 성공했다. 두 조건은 재개 여부와 진행 메시지 지시도 달라 개별 효과를 분리한 통제 실험은 아니다.

- [예산 확대 기록](experiments/budget-extension-r1/REPORT.md)
- [소량 표시·오류 우선 수정 결과](experiments/incremental-repair-r1/REPORT.md) · [리플레이](experiments/incremental-repair-r1/replay.html)
- [전체 개요 + 선택적 세부 관찰](experiments/selective-view-r1/REPORT.md): 동일한 표시·수정 조건에서 진행했으나 API 잔액 소진으로 22,448 생성 토큰에 중단되어 완성 여부는 판정 보류.
- [Astra 서브에이전트 이어 풀기](experiments/subagent-astra-selective-r1/REPORT.md) · [리플레이](experiments/subagent-astra-selective-r1/replay.html): 선택적 관찰 기록과 표시를 이어받아 추가 45분 실행했지만 미완료. 도구 요청 60회, 변 변경 154회, 국소 오류 2건은 모두 다음 행동에서 해소. 생성 토큰은 미측정.
- [시야 제한 해제 후 완성](experiments/subagent-astra-full-view-r1/REPORT.md) · [실패 원인 분석](experiments/subagent-astra-selective-r1/FAILURE_ANALYSIS.md): 같은 에이전트와 오답 보드를 유지한 채 전체 정보를 제공하자 추가 15.1분, 표시 20회로 해결했다. 시야 변경과 추가 시간이 함께 있는 연속 실행이다.
- [Sol 6.2 전체 시야 실행](experiments/subagent-sol-full-view-r1/REPORT.md) · [리플레이](experiments/subagent-sol-full-view-r1/replay.html): Astra와 같은 시작 보드에서 30.4분, 표시 21회·변 변경 135회로 해결했다. 즉각적인 국소 오류는 없었다. Sol은 새 대화에서 시작해 공개 기록 일부를 읽었다.

같은 47면·217면 보드를 각 입력 모드에서 한 번씩 비교했다. 두 모드 모두 진행 메시지를 요청했고 같은 모델·예산을 사용했다.

| 보드 | 숫자-정보 모드 | 이미지 모드 |
|---|---|---|
| 47면·110변 | 성공 | 성공 |
| 217면·472변 | 88개 표시 중 22개 오류, 미완성 | 90개 표시 중 3개 오류, 미완성 |

217면은 둘 다 생성 토큰 한도에 도달했다. 기본 전략은 두 모드 모두 면의 안팎을 분류하는 방식이었다. 이미지 모드는 그린 경로에서 작은 고리 두 개를 발견한 뒤 잘못된 선 19개를 지우고 올바른 선 17개를 추가했다. 모드별 1회이므로 일반적인 성능 우위를 뜻하지 않는다.

- [숫자-정보 / 이미지 비교와 분석](experiments/20261128T004403Z-415db0/RESULTS.md)
- [비교 리플레이 인덱스](experiments/20261128T004403Z-415db0/index.html)
- [초기 숫자-정보 모드 6회 결과](experiments/20261127T151647Z-336f6a/RESULTS.md)
- [하네스 조건·추론 요약 조사](HARNESS.md)
- [10면 소규모 검증](SMALL.md), [47면 확대 검증](LARGER.md), [217면 확장 검증](EXPANDED.md)

리플레이 HTML은 저장소를 내려받아 브라우저에서 열면 동작한다. 공개 로그에서는 암호화된 API 상태·API 식별자·로컬 경로를 제거했다. 퍼즐 JSON에는 연구자 검증용 정답이 들어 있지만 모델 입력은 공개 기하·단서만 추출하거나 그 정보로 그린 이미지로 제한한다.
