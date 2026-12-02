# 두 번째 IP에서 테스트 재현하기 · VestaRV PWM

PWM은 주기적으로 신호를 켰다 껐다 하는 회로다. VestaRV의 PWM에는 소프트웨어가 고장 대응을 요청하는 1비트 명령 `FLTTRIG`가 있다. 고장 처리를 켠 상태에서 이 비트에 1을 쓰면 하드웨어가 이벤트 펄스를 한 번 내고 상태 플래그를 세운다. 0을 쓰면 펄스와 플래그 모두 0이다. 여기서 `accepted`는 **해당 값으로 고장 대응이 발동했는지**를 뜻한다. 0을 쓰는 버스 트랜잭션도 정상 완료된다. [원본 명세](https://github.com/maxxseminario/VestaRV/blob/362ef5ffe5925f514dd98d9e61061b0fcc99dfab/hdl/common/regs/rdl/pwm.rdl#L65-L87) · [원본 RTL의 명령 처리](https://github.com/maxxseminario/VestaRV/blob/362ef5ffe5925f514dd98d9e61061b0fcc99dfab/hdl/common/periph/PWM.vhd#L231-L253)

## 직접 실행하기

저장소 최상위 디렉터리에서 실행한다. Python 3.11 이상, uv, Git, GHDL이 필요하다. Ubuntu에서는 `sudo apt install ghdl`로 시뮬레이터를 설치할 수 있다. 이 예제는 Linux x86-64와 GHDL 6.1.0 (mcode)에서 확인했다. 준비된 RTL과 원래 테스트벤치가 저장소 안에 있어 VestaRV 전체를 내려받을 필요가 없다.

```sh
ghdl --version
uv sync --frozen
run_dir=$(mktemp -d)
uv run rdl-testbridge prepare examples/second-ip/case.toml -o "$run_dir/pwm"
cat "$run_dir/pwm/tests.patch"
uv run rdl-testbridge verify examples/second-ip/case.toml --bundle "$run_dir/pwm"
```

패치에는 값 0과 1을 각각 검사하는 pytest 함수 두 개가 들어간다. 검증 출력의 `baseline.passed`에는 리셋 테스트 하나, `after.passed`에는 같은 리셋 테스트와 새 테스트 두 개가 있어야 한다. `verify`는 테스트 디렉터리의 임시 복사본에서 패치를 실행한다. [기존 테스트와 연결하는 Python 코드](../examples/second-ip/test_pwm_trip.py) · [버스에 값을 쓰고 관측하는 VHDL](../examples/second-ip/probe.vhd.inc)

## 어떤 입력을 바꿨나

공개 원본 커밋은 `362ef5ffe5925f514dd98d9e61061b0fcc99dfab`다. 업스트림 명세가 정의한 이름 있는 명령 코드는 `TRIP_THE_FAULT_IF = 1'h1`이다. 이 실험에서는 이전 판본을 **가정하여** 복사본에서 숫자 한 자리를 `1'h0`으로 바꿨다. 이전 판본의 설명에는 여전히 “1을 쓰면 발동한다”는 문장이 남으므로 열거값과 설명이 충돌한다. 이 차이는 생성기가 읽는 명세 항목과 사람이 검토할 설명을 함께 보여준다. 새 판본은 원본 RDL 바이트 그대로다. 실제 VestaRV의 수정 이력으로 해석할 수 있는 것은 고정 커밋의 내용까지다. [명세 원본](../examples/second-ip/upstream/head/pwm.rdl) · [실험용 이전 판본](../examples/second-ip/fixture/base/pwm.rdl) · [소스 경로와 SHA-256](../examples/second-ip/upstream/provenance.json)

실행기는 VestaRV의 PWM RTL 전체와 버스 레지스터 블록을 컴파일한다. 원래 `PWM_tb`에 시험용 자극을 임시로 삽입해, 업스트림 버스 드라이버로 실제 쓰기 한 번을 수행하고 상태 레지스터 `PWMxSR.FLTF`를 읽는다. 기존 이벤트 모니터에서 펄스 시작 횟수와 high였던 사이클 수도 읽는다. Python 테스트는 세 관측값을 명세에서 얻은 기대와 비교한다. 원래 벤치에도 이 동작을 다루는 그룹이 있다. 이 예제에서 추가한 기능은 명세 diff로부터 그 작업을 다시 실행할 회귀 테스트 두 건을 만드는 것이다. [기존 벤치의 FLTTRIG 검사](https://github.com/maxxseminario/VestaRV/blob/362ef5ffe5925f514dd98d9e61061b0fcc99dfab/hdl/common/tb/PWM_tb.vhd#L830-L850)

| 테스트 대상 | FLTTRIG=0의 상태·펄스 수·high 사이클 | FLTTRIG=1의 상태·펄스 수·high 사이클 | 동일한 패치의 결과 |
|---|---|---|---|
| 공개 원본 PWM RTL | 0, 0, 0 | 1, 1, 1 | 리셋 및 새 테스트 2개 통과 |
| 쓰기 판정 한 비트를 반전한 실험용 RTL | 1, 1, 1 | 0, 0, 0 | 리셋 통과, 새 테스트 2개 실패 |

다음 명령은 같은 패치를 두 번째 행의 회로에 적용한다. 실패한 테스트 두 개와 종료 코드 1이 결함을 잡았다는 증거다. `VESTA_PWM_REVISION=stale`은 GHDL 임시 컴파일 디렉터리에 만든 복사본에서만 한 비트를 반전한다.

```sh
VESTA_PWM_REVISION=stale uv run rdl-testbridge verify examples/second-ip/case.toml --bundle "$run_dir/pwm"
```

설명에 공백만 추가한 대비 사례는 `no_patch`와 빈 벡터 목록을 생성한다. 마지막 pytest 명령은 해시 검사, 공백 변경, 생성 테스트의 성공·실패, 자극을 추가하지 않은 원본 GHDL 벤치까지 확인한다. 원본 벤치는 자체 점검용으로 고의 실패 한 건을 포함하므로 최종 `PWM_TB PASS (1 expected negative-control failure)` 판정을 확인한다. 이 한 건은 위 표에서 새 테스트 두 개가 RTL의 반전 결함을 잡은 실험과 별도다.

```sh
uv run rdl-testbridge prepare examples/second-ip/cosmetic.toml -o "$run_dir/pwm-space"
cat "$run_dir/pwm-space/vectors.json"
uv run python -m pytest -q tests/test_second_ip.py
```

선별한 VestaRV 소스에는 MIT 라이선스가 적용된다. [원본 라이선스](../examples/second-ip/upstream/LICENSE)
