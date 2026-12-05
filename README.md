# RDL TestBridge

검증 엔지니어가 SystemRDL 명세 변경이나 FIFO 동작 검증을 요청하고, 근거 확인부터 승인·시뮬레이션·결과 인계까지 수행하는 RTL 검증 작업대입니다. 레지스터 변경은 기존 pytest에 적용할 Git 패치로, FIFO 요청은 클록별 점수판 결과로 남습니다. 팀에서는 동일한 FastAPI 서비스와 MCP 도구, SQLite 실행 이력을 사용합니다.

**[대표 데모 열기](https://sokldjs554.github.io/rdl-testbridge/)** · [팀 서버와 직접 실행하기](docs/integrated.md) · [통합판 실행 근거](evidence/integration)

예를 들어 Caliptra의 DMA 블록 크기는 12비트에 128을 담을 수 있지만, 변경된 RTL은 128바이트 전송을 거부한다. 이 프로젝트가 만든 테스트는 이전 RTL에서 그 차이를 실제로 잡는다. [명세가 바뀐 PR](https://github.com/chipsalliance/caliptra-rtl/pull/1369) · [생성된 패치](evidence/examples/caliptra/tests.patch) · [이전 RTL의 실패 기록](evidence/examples/caliptra/verify-base.json)

## 변경 검토 작업대

[작업대 열기](https://sokldjs554.github.io/rdl-testbridge/) · [내 RDL과 로컬 시뮬레이터 연결](https://sokldjs554.github.io/rdl-testbridge/guide.html) · [공고·도구 비교와 설계 결정](docs/workbench-design.md)

Caliptra의 기본 검사는 변경 전후 모두 통과했지만, 예전 RTL은 128·256바이트까지 허용했다. 검증 계획을 승인하면 두 RTL에서 합성한 판정 회로에 패치의 테스트를 실행한다. 12비트 전체 입력도 대조해 패치가 놓친 512·1024·2048을 찾아낸다. 값을 추가하고 다시 승인하면 보강한 Git 패치와 검토 기록을 가져갈 수 있다.

같은 첫 화면에서 검토 대상 **PLL 분주기**를 선택하면 잠금 상태가 빠진 검사를 검토할 수 있다. 검색된 소스, 로컬 모델의 판단 보류 응답, 설계 담당자에게 확인할 질문을 한 화면에서 확인하고 보류 기록을 저장한다. [조건부 명세와 기존 검사](examples/review-pll)

대표 리뷰어는 저장된 기준 실행과 브라우저에서 다시 실행한 점수를 구분합니다. 패치 밖 불일치 표에서 값을 선택하고 **회귀 검사에 추가**하면 Git 패치가 바뀝니다. 새 패치를 승인하고 실행한 뒤 검토 ZIP을 내보냅니다. [기존 검증 콘솔](https://sokldjs554.github.io/rdl-testbridge/console.html)에서 명세 편집, 자기 설계 가져오기와 FIFO 검증을 이어갈 수 있습니다.

자기 설계에서는 `review-pack`으로 명세·검사 소스·선택적 측정 CSV를 묶어 브라우저에서 검토한다. `serve-review`는 같은 화면을 루프백에서 열어 신뢰하는 프로젝트의 실제 pytest와 로컬 EDA 도구를 실행한다. `check-reviewed`는 입력 해시와 채택한 패치를 다시 계산한 뒤 별도 복사본에서 검증한다. 공개 사이트의 사용자 파일은 브라우저 메모리에서 처리한다. ADC 샘플 수 연습 프로젝트에는 의도적인 RTL 결함, 파형 대신 사용한 관측 CSV 생성기, 회귀 테스트가 포함되어 있다.

## 첫 실행

Linux에서 Git, Python 3.11 이상, uv, Icarus Verilog 및 GHDL을 설치한다. Debian/Ubuntu에서는 시스템 도구를 `sudo apt-get install git iverilog ghdl`로 설치할 수 있다. Docker만 있다면 아래 컨테이너 절차를 사용한다. 저장소 루트에서 실행한다.

```sh
uv sync --frozen
case_file=examples/caliptra/case.toml
run_dir=$(mktemp -d)
uv run --frozen rdl-testbridge prepare "$case_file" -o "$run_dir/dma"
cat "$run_dir/dma/tests.patch"
uv run --frozen rdl-testbridge verify "$case_file" --bundle "$run_dir/dma"
CALIPTRA_CASE_REVISION=base uv run --frozen rdl-testbridge verify "$case_file" --bundle "$run_dir/dma"
```

첫 검증은 21개가 통과한다. 마지막 명령은 의도적으로 이전 RTL에 같은 패치를 적용한다. 기존 테스트 1개는 통과하고, 128과 256을 검사하는 두 테스트가 실패해 종료 코드 1을 돌려준다. 두 실행은 모두 임시 복사본에서 이루어진다. 생성물의 쓰임새는 다음과 같다.

| 생성물 | 검토자가 할 일 |
|---|---|
| `assessment.json` | 선택한 필드, 전후 명세의 원문과 줄 번호, 다른 변경, 소비 코드의 인용, 입력 SHA-256을 확인한다. |
| `vectors.json` | 검사할 값과 기대 동작, 각 값을 선택한 이유를 검토한다. |
| `tests.patch` | 기존 테스트에 추가할 diff를 리뷰한다. `verify` 출력에는 기존·추가 테스트별 실행 결과가 남는다. |
| `model-review.json` | 로컬 모델을 선택한 경우 검토할 소스 행과 검증된 제안을 읽는다. |

## 내 파일로 실행하기

1. 작업 디렉터리에 기존 테스트와 그 의존 파일, 전후 버전의 RDL을 준비한다. 테스트는 해당 디렉터리에서 `python -m pytest`로 실행할 수 있어야 한다.
2. 실제 DUT를 관측하는 최상위 함수 `check_value(value, accepted)`를 기존 Python 테스트에 연결한다. DMA의 `accepted`는 크기 검사 통과, PWM의 `accepted`는 고장 이벤트 발동을 뜻한다. 자신의 IP에서는 **무엇을 읽어 합격을 판정할지** 직접 정한다. 예제 검사기는 Icarus와 GHDL 출력에서 관측값을 읽는다. [함수 계약](docs/adapter.md)
3. 프로젝트 루트에 `case.toml`을 둔다. `entity`에는 elaboration 후 전체 경로를 적고, `sources`에는 영향받을 가능성이 있는 펌웨어·테스트·RTL 파일을 지정한다. 아래 경로와 이름은 자기 프로젝트에 맞게 바꾼다. [설정 전체 예시](docs/input.md)

```toml
[input]
base = ["before/uart.rdl"]
head = ["after/uart.rdl"]
top = "uart"

[consumer]
entity = "uart.buffer"
file = "tests/test_uart.py"
callable = "check_value"
sources = ["tests/test_uart.py"]
```

```sh
project_dir=/path/to/your/project
run_dir=$(mktemp -d)
uv run --frozen rdl-testbridge inspect "$project_dir/case.toml"
uv run --frozen rdl-testbridge prepare "$project_dir/case.toml" -o "$run_dir/proposal"
uv run --frozen rdl-testbridge verify "$project_dir/case.toml" --bundle "$run_dir/proposal" > "$run_dir/result.json"
# 패치 검토 후 작업 트리에 반영하려면
git -C "$project_dir" apply --check "$run_dir/proposal/tests.patch"
git -C "$project_dir" apply "$run_dir/proposal/tests.patch"
```

`review`이면 prepare가 근거를 저장하고 코드 2로 종료한다. `no_patch`는 코드 0이며 패치 파일이 없다. 형식 오류와 컴파일 실패도 코드 2지만 진단을 stderr로 내보낸다. `verify`는 입력과 번들을 다시 대조한 뒤 신뢰하는 프로젝트의 테스트를 실행한다. 테스트 프로세스는 실행한 계정의 권한을 가진다. [예제와 다른 UART 입력을 만드는 CLI 테스트](tests/test_cli.py)

## 재현 결과

| 입력 | 독립적으로 관측한 동작 | 패치를 적용한 결과 |
|---|---|---|
| Caliptra #1369, 실제 변경 전후 | 원본 RTL의 블록 크기 판정식에 12비트 입력 전체 4,096개를 적용 | 패치가 고른 20개 값 중 128·256에서만 이전 RTL과 신규 기대가 갈렸다. |
| VestaRV PWM, 원본 및 실험용 변경 | 원본 VHDL, 버스 드라이버와 이벤트 모니터로 상태 플래그·펄스 수·high 사이클 관측 | 원본에서 리셋과 쓰기 검사 3개 통과. 의도적으로 판정을 뒤집은 RTL에서 쓰기 0·1 검사 모두 실패. |
| 설명 수정 대조군 2건 | Caliptra #1534의 다른 필드 참조명 정정, PWM 대상 필드의 공백만 변경 | 양쪽 모두 패치 0개. Caliptra의 다른 필드에 생긴 문구 변경은 별도 검토 항목에 표시. |

Caliptra용 추가 변환기는 동일한 벡터를 업스트림의 실제 C 펌웨어 smoke test에 넣는 패치를 만든다. 원본 Makefile로 RISC-V ELF와 프로그램 이미지를 빌드했다. 링크한 초기 빌드 기록에서는 Arm 모델 파일 부재로 전체 칩 실행이 중단됐다. 이후 사용자가 별도 Codespaces에서 확인한 신규 RTL DMA 스모크 테스트와 이 판정식 검사는 서로 다른 실행이다. VestaRV는 고정된 공개 커밋의 동작과 로컬에서 만든 반례를 대조한다. [Caliptra 절차·원본 빌드 기록](docs/caliptra.md) · [PWM 절차·출처](docs/second-ip.md) · [실행 결과 원본](evidence/examples/summary.json)

```sh
uv run --frozen python -m pytest -q
uv run --frozen python scripts/check_examples.py "$(mktemp -d)/receipts"

# 독립 컨테이너에서 재현
docker build -t rdl-testbridge .
docker run --rm --network none rdl-testbridge python -m pytest -q
docker run --rm --network none rdl-testbridge python scripts/check_examples.py /tmp/receipts
```

## 범위와 근거

- 지원 대상은 부호 없는 수치 집합·포함 범위를 명시한 제한된 영문 설명과 이름 있는 enum 인코딩의 일부 변경이다. 시퀀스, 타이밍, 여러 필드의 상호작용, 애매한 문장은 엔지니어의 판단이 필요하다. 검사 함수와 검사할 엔티티의 연결도 사람이 지정한다.
- 로컬 LLM은 펌웨어와 RTL에서 검토할 행을 골라 인용한다. 기대값과 테스트 코드는 명세 비교 및 결정적 생성기가 만든다. 실제 모델 응답이 검증기에서 거절된 경우도 기록했다. [서빙·평가 절차](docs/model.md) · [응답 원본](evidence/model.json)
- 공개 원본 파일은 각 예제의 라이선스와 리비전을 따른다. 새 CLI, 어댑터, 실험용 변형, 문서와 검증은 Codex가 작성·수행했고 사용자가 문제 방향을 선택했다. 실제 설계팀 사용성 평가나 절감 시간 측정은 아직 없다. [직무 항목별 증거와 미구현 범위](docs/role.md)
