# 내 프로젝트로 케이스 작성하기

기존 pytest 테스트 파일, 기준 버전과 변경 버전의 SystemRDL, 소비자 코드의 근거 파일이 함께 들어 있는 디렉터리에 `case.toml`을 둔다. 경로는 모두 이 파일의 디렉터리를 기준으로 해석한다. 다음 예시는 Caliptra DMA의 블록 크기를 검증하는 설정이다.

```toml
[input]
base = ["upstream/base/axi_dma_reg.rdl"]
head = ["upstream/head/axi_dma_reg.rdl"]
top = "axi_dma_reg"

[consumer]
entity = "axi_dma_reg.block_size"
file = "test_dma_block_size.py"
callable = "check_value"
sources = [
    "upstream/base/smoke_test_dma.c",
    "upstream/head/smoke_test_dma.c",
    "upstream/head/axi_dma_ctrl.sv",
]
observed_accepts = [128]
```

- `base`와 `head`는 비어 있지 않은 파일 배열이다. 타입 정의와 주소맵이 다른 파일에 있다면 예를 들어 `["rdl/types.rdl", "head/map.rdl"]`처럼 컴파일 순서대로 적는다. 생략할 수 있는 `top`은 elaboration 대상 정의 이름이다.
- `entity`는 비교 결과의 전체 엔티티 경로다. `axi_dma_reg.block_size`처럼 레지스터를, `pwm.PWMxCR.FLTTRIG`처럼 필드를 지정할 수 있다. 대소문자를 구분한다.
- `file`과 `callable`은 기존 Python 테스트 파일과 그 안의 최상위 동기식 검사 함수를 지정한다. 함수는 `check_value(value, accepted)`와 같은 방식으로 호출 가능해야 한다. 런타임 관측값이 기대와 다르면 검사가 실패해야 한다. [어댑터 계약](adapter.md)
- `sources`는 소비자 코드에서 근거를 찾을 파일 목록이다. 배열 원소는 실제 파일이어야 한다. `glob`이나 셸 명령은 해석하지 않는다.
- `observed_accepts`는 선택 항목이다. 이전 리비전의 실행에서 실제 허용을 관측한 음이 아닌 정수를 입력한다. Caliptra에서 128은 이전 RTL이 허용했고 변경된 규칙이 거절하는 값이다. 이전에 허용된 값의 목록은 새 기대값을 결정하지 않는다. 각 `accepted`는 변경 후 명세의 명시적 규칙으로 계산한다. [Caliptra 예제](../examples/caliptra)

## 지원하는 입력과 경계값

프로젝트 내부의 경로를 `/`로 구분해 적는다. TOML에 절대 경로와 `..`를 사용할 수 없다. RDL 안에서 큰따옴표나 꺾쇠로 감싼 리터럴 파일명을 사용하는 `include` 지시어는 포함하는 파일을 기준으로 해석한다. 예를 들어 하위 디렉터리에서 `../shared/types.rdl`을 포함할 수 있으며 최종 경로는 케이스 루트 안에 있어야 한다. 일반 매크로와 내장 Perl은 구분하며 내장 Perl, 동적 include, 순환 참조, 외부 경로는 컴파일 전에 오류로 보고한다.

| 변경 후 값을 규정하는 형식 | 선택하는 테스트 입력 |
| --- | --- |
| 허용 집합 `{"kind":"set","values":[0,4,8,16,32,64]}` | 집합 원소와 인접값, 표현 가능한 첫 번째 불허값을 고른다. 집합이 크면 정렬한 원소에서 양 끝을 포함해 최대 8개를 표본으로 고른다. |
| 포함 범위 `{"kind":"range","min":2,"max":6}` | 2와 6, 각 경계의 바로 아래와 위 값을 고른다. 전후 규칙이 모두 범위라면 이전 상한에 1을 더한 값이 새 범위에 포함될 때 그 값도 추가한다. |
| 이전 수락 관측값 | 표현 가능한 값 중 현재 불허값 최대 4개, 현재 허용값 최대 2개를 추가한다. |

각 행은 `value`, `accepted`, `reason`을 가진다. 중복을 제거한 뒤 값순으로 정렬하며 하나의 규칙에서 최대 33개를 생성한다. 12비트 부호 없는 입력의 유효 범위는 0부터 4095다. 4096은 0으로 바꾸어 검사하지 않는다. 모든 값이 허용되는 필드에는 범위 밖 불허 테스트가 생기지 않는다. 규칙이 없거나 모호한 변경은 검토 대상으로 남는다.

프로젝트 루트에서 `uv run pytest -q tests/test_inputs.py`를 실행하면 실제 SystemRDL 컴파일러의 중첩 include 처리, 경로와 값 검증, Caliptra 경계값 선택을 재현할 수 있다.
