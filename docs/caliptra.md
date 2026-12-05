# Caliptra DMA 블록 크기 변경 재현

Caliptra의 PR #1369는 DMA 블록 크기를 64바이트로 제한했다. 레지스터 주소와 필드 폭은 그대로였으며, SystemRDL에서 달라진 부분은 레지스터 설명이었다. 같은 PR의 RTL에는 `value > 12'd64` 검사가 추가됐고 펌웨어 smoke test의 성공 시나리오 두 곳은 256에서 64로 바뀌었다. 또 128바이트 전송이 거절되는지 확인하는 검사가 추가됐다. [상위 변경](https://github.com/chipsalliance/caliptra-rtl/pull/1369) · [SystemRDL](https://github.com/chipsalliance/caliptra-rtl/blob/83423edead28c1fc47af892242d20927ac4c74b9/src/axi/rtl/axi_dma_reg.rdl#L234-L250) · [RTL](https://github.com/chipsalliance/caliptra-rtl/blob/83423edead28c1fc47af892242d20927ac4c74b9/src/axi/rtl/axi_dma_ctrl.sv#L544-L548) · [128바이트 입력](https://github.com/chipsalliance/caliptra-rtl/blob/83423edead28c1fc47af892242d20927ac4c74b9/src/integration/test_suites/libs/soc_ifc/soc_ifc.c#L703-L705)

## 명세와 실행 결과

컨트롤러의 기본 데이터 폭은 32비트이고 블록 크기 필드의 폭은 12비트다. 이 예제의 소비자 함수는 고정된 원본 RTL에서 `cmd_inv_block_size` 대입문 하나를 추출해 독립된 SystemVerilog 모듈 안에서 Icarus로 실행한다. 0부터 4095까지 입력을 모두 넣고 수락 여부를 기록한다. 펌웨어가 보는 주소와 전송 프로토콜까지 재현하는 작업은 아래의 원본 C smoke test가 담당한다. [소비자 함수](../examples/caliptra/test_dma_block_size.py)

| 실행 대상 | 수락한 블록 크기(바이트) |
|---|---|
| 변경 전 RTL 판정식 | 0, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048 |
| 변경 후 RTL 판정식 | 0, 4, 8, 16, 32, 64 |

0은 최대 길이 AXI 트랜잭션을 사용한다는 별도 의미를 가진다. 이전에 수락된 관측값으로 등록한 128과 256은 모두 변경 전 RTL에서 확인했다. 변경 전 실제 smoke test도 256을 성공 입력으로 두 번 사용했다. 같은 형식으로 기존 C 테스트가 128 성공을 검증했다는 근거는 없다. [변경 전 C 호출](https://github.com/chipsalliance/caliptra-rtl/blob/e89df083acf5e3818f9974b93826156f199754f3/src/integration/test_suites/smoke_test_dma/smoke_test_dma.c#L389-L417)

저장소 루트에서 실행한다. `iverilog`와 `vvp`가 PATH에 있어야 한다. 출력 디렉터리는 새 경로를 지정한다.

```sh
uv run rdl-testbridge prepare examples/caliptra/case.toml -o /tmp/caliptra-bundle
uv run rdl-testbridge verify examples/caliptra/case.toml --bundle /tmp/caliptra-bundle
CALIPTRA_CASE_REVISION=base uv run rdl-testbridge verify examples/caliptra/case.toml --bundle /tmp/caliptra-bundle
uv run rdl-testbridge inspect examples/caliptra/cosmetic.toml
```

첫 검증은 기존 테스트 1개와 생성된 20개가 통과한다. 두 번째 검증은 이전 RTL에서 기존 테스트가 통과한 뒤, 생성한 검증 중 128과 256에서만 실패한다. 같은 IP의 PR #1534는 설명 속 레지스터 참조 이름을 고친 대조군이다. `cosmetic.toml`의 입력에서는 블록 크기 테스트를 추가할 근거가 없다. [대조 PR](https://github.com/chipsalliance/caliptra-rtl/pull/1534)

## 실제 C 회귀 시험에 적용

Caliptra 전용 어댑터는 같은 번들의 20개 입력과 기대값을 변경 후 커밋의 원본 `smoke_test_dma.c`에 추가하는 패치를 만든다. 원래 있던 두 개의 64바이트 전송 검사를 보존하고, 두 번째 전송이 끝난 뒤 FIFO의 자동 공급과 복구 모드가 활성화된 구간에서 새 검사를 실행한다. 각 값으로 실제 메일박스 전송을 시작한 뒤, 수락을 기대하면 기존 완료 확인 함수, 거절을 기대하면 기존 오류 확인 함수를 호출한다. [패치 생성기](../examples/caliptra/native_patch.py) · [생성된 C 패치](../examples/caliptra/evidence/smoke_test_dma.patch)

```sh
uv run python examples/caliptra/native_patch.py --bundle /tmp/caliptra-bundle --output /tmp/caliptra-native.patch
git clone --recurse-submodules https://github.com/chipsalliance/caliptra-rtl.git /tmp/caliptra-src
git -C /tmp/caliptra-src checkout --detach 83423edead28c1fc47af892242d20927ac4c74b9
git -C /tmp/caliptra-src submodule update --init --recursive
git -C /tmp/caliptra-src apply --check /tmp/caliptra-native.patch
git -C /tmp/caliptra-src apply /tmp/caliptra-native.patch
```

상위 Makefile과 xPack RISC-V Embedded GCC 14.2.0-3을 사용해 패치 전후에 각각 RV32 실행 파일과 `program.hex`를 만들었다. 아래 명령은 새 빌드 디렉터리에서 같은 컴파일 옵션을 사용한다. 두 개의 객체는 인라인 처리를 위해 기본 최적화로 빌드하고, 나머지는 96 KiB ROM에 맞도록 크기 최적화를 적용했다.

```sh
export CALIPTRA_ROOT=/tmp/caliptra-src
export CALIPTRA_WORKSPACE=/tmp
export ADAMSBRIDGE_ROOT="$CALIPTRA_ROOT/submodules/adams-bridge"
mkdir -p /tmp/caliptra-fw-build
make -C /tmp/caliptra-fw-build -f "$CALIPTRA_ROOT/tools/scripts/Makefile" \
    GCC_PREFIX=riscv-none-elf TESTNAME=smoke_test_dma PLAYBOOK_RANDOM_SEED=1 caliptra_isr.o aes.o
make -C /tmp/caliptra-fw-build -f "$CALIPTRA_ROOT/tools/scripts/Makefile" \
    GCC_PREFIX=riscv-none-elf TESTNAME=smoke_test_dma PLAYBOOK_RANDOM_SEED=1 BUILD_CFLAGS=-Os program.hex
```

| 원본 Makefile 빌드 | ELF text | ELF data | ELF bss | 결과 |
|---|---:|---:|---:|---|
| 변경 후 원본 C smoke | 65,546 B | 24,624 B | 384 B | RV32 링크 및 이미지 생성 |
| 생성 벡터 20개 추가 | 65,702 B | 24,704 B | 384 B | RV32 링크 및 이미지 생성 |

초기 재현에서는 두 빌드 모두 펌웨어 이미지를 생성했으나, 상위 파일 목록에 지정된 Arm AXI Protocol Checker `Axi4PC.sv`가 없어 `verilator` 타깃이 중단됐다. [빌드 기록과 SHA-256](../examples/caliptra/evidence/firmware-build.json) · [상위 Verilator 환경 요구사항](https://github.com/chipsalliance/caliptra-rtl/blob/83423edead28c1fc47af892242d20927ac4c74b9/README.md#caliptra-top-verilator-steps) · [상위 파일 목록](https://github.com/chipsalliance/caliptra-rtl/blob/83423edead28c1fc47af892242d20927ac4c74b9/src/integration/config/caliptra_top_tb.vf#L625)

후속 Codespaces 실행에서는 신규 RTL의 전체 칩 모델에서 DMA 스모크 테스트를 수행했다. 블록 크기를 각각 128바이트와 256바이트로 설정한 요청 직후에 DMA 오류 상태가 보고됐고, 이어서 `* TESTCASE PASSED`와 `VerilatorTB: End of sim`을 확인했다. 앞서 보고한 이전 19/21·신규 21/21은 각 RTL에서 추출한 DMA 길이 판정식의 pytest 결과다.

## 출처

동작 변경의 두 커밋과 설명 정정의 두 커밋에서 필요한 파일을 그대로 보관했다. 이 AXI DMA RDL은 단독으로 elaboration할 수 있다. C와 RTL은 각 원본의 SPDX 헤더를 보존했다. 매니페스트는 모든 스냅샷의 상위 파일 경로, 40자리 커밋, Git blob ID, SHA-256을 담고 있으며 테스트에서 바이트 무결성을 검증한다. [스냅샷 매니페스트](../examples/caliptra/upstream/manifest.json) · [상위 Apache 2.0 라이선스](../examples/caliptra/upstream/LICENSE)
