# 레지스터 변경 검토 작업대의 설계 근거

## 대상으로 삼은 업무

명세 변경을 맡은 검증 엔지니어가 기존 검사에서 빠진 입력을 찾아 테스트에 추가하고 두 RTL의 결과를 코드 리뷰에 넘기는 작업이다. 퀄리타스반도체 SW Engineer_ADT 공고의 설계·검증 단계 분해, 검색 근거, 실행 전 검토, EDA 도구 호출, 실행 기록을 이 흐름에 배치했다. 2026-12-02에 확보한 회사 채용 페이지 본문을 다시 읽었다. 이번 재조회에서 채용 사이트는 HTTP 403을 반환했다. 회사 내부 시스템과 설계 데이터를 사용하지 않았다. [회사 공고](https://q-semi.career.greetinghr.com/ko/o/244478)

## 다른 도구에서 확인한 입출력과 적용 판단

| 출처와 조사 방식 | 누가 무엇을 가져와 어디에 쓰는가 | 작업대에 반영한 결정 |
|---|---|---|
| [PeakRDL](https://github.com/SystemRDL/PeakRDL) · upstream README 열람 | CSR 설계자가 SystemRDL로부터 RTL과 소프트웨어 접근 계층 등을 생성한다. | 기존 RTL을 유지하고, 프로젝트의 검사 함수를 호출하는 Git 패치를 출력한다. |
| [OpenTitan regtool](https://opentitan.org/book/util/reggen/index.html) · 공식 문서 열람 | IP 설계자가 Hjson 레지스터 정의에서 RTL, 문서, C 헤더를 생성한다. | 명세 파일과 소스 위치를 보여주고 승인 시 파일의 SHA-256을 기록한다. |
| [cocotb](https://github.com/cocotb/cocotb) · 프로젝트 README 열람 | 검증자가 Python 테스트벤치로 Verilog/VHDL 설계의 동작을 관측한다. | DUT 관측과 명세 기대값을 별도로 취급한다. 공용 웹에서는 외부 측정값, 로컬에서는 사용자가 연결한 실제 검사 함수를 사용한다. |
| [RTL Verification Projects](https://github.com/lsy49055089/RTL-Verification-Projects/blob/10e2cf6c730e6e0fb974ab20c61c9da6ff089cbd/scripts/check_rtl.sh) · CI 셸 코드 열람 | 프로젝트 작성자가 SPI·I2C·UART/FIFO의 RTL을 Icarus에 넣어 elaboration 성공 여부를 CI로 전달한다. | 컴파일 성공, 기존 테스트 결과, 패치 후 실행 결과를 분리한다. 이 비교 대상 CI를 직접 재실행하지 않았다. |
| [PeakRDL-check](https://github.com/chrismcdev/PeakRDL-check) · 이 프로젝트의 기존 동일 입력 PoC 원본 재검토 | 레지스터 담당자가 두 명세의 diff를 받아 변경 분류와 위치를 확인한다. | Caliptra #1369·#1534에서 모두 documentation 1건을 기록했다. TestBridge에서 동작 제약 변경은 패치를, 설명 정정은 추가 검사 0건을 냈다. [원본](../evidence/peakrdl) · [절차](role.md) |
| [Caliptra DMA 변경](https://github.com/chipsalliance/caliptra-rtl/pull/1369) · 업스트림 PR, 고정 RTL, 실제 Icarus·Yosys 검증 | 변경된 DMA 제약을 지원하는지를 RTL과 펌웨어 검사로 확인한다. | 기존 검사 밖에 있는 입력도 조회하고, 차이가 난 값을 클릭해 다음 회귀에 포함한다. |

이 비교에서 확인하려는 것은 검사 생성 이후의 사용성이다. 현업에서 쓰던 테스트 파일에 바로 적용되는 diff, 그 검사가 놓친 값, 채택 여부, 원본에 적용하기 전의 로컬 재현 기록을 한 변경 건에 묶었다. 기능 수나 상용 도구 대비 정확도 우위를 측정한 벤치마크는 아니다.

## 실행과 판단의 경계

| 단계 | 도구와 결과 | 사람의 판단 |
|---|---|---|
| 로컬 명세 비교 | SystemRDL compiler와 기존 분석기가 수치 규칙, 소스 행, 관련 코드 후보를 검토 패키지로 만든다. 옵션으로 루프백 LLM 제안도 포함한다. | 엔티티와 검사 함수, 근거로 포함할 파일을 지정한다. 불명확한 규칙은 검토 상태에서 멈춘다. |
| 계획과 검증 | 패치와 입력 해시를 표시한다. 공개 Caliptra 모드는 합성한 두 회로를 평가한다. 자체 프로젝트의 공개 웹 모드는 CSV 관측값을 비교하며 누락은 미측정으로 남긴다. | 계획 승인 후 실행한다. 명세나 추가할 값을 바꾸면 다시 승인한다. |
| 반례 보강 | 둘 중 한 리비전에서 기대값과 달랐지만 제안 패치에서 빠진 입력을 찾는다. | 그 입력을 회귀 검사에 추가할지 정한다. |
| 인계 | 채택 ZIP에 tests.patch, plan.json, review.json을 담는다. 반려 ZIP에는 사유와 기록이 담긴다. 로컬 워크벤치로 실행했다면 두 pytest 기록도 담는다. | 같은 파일을 대상으로 로컬에서 재실행하거나 Git 리뷰에 넘긴다. |

공개 GitHub Pages는 인증된 다중 사용자 승인 시스템이 아니다. 로컬 워크벤치는 실행 시 선택한 신뢰된 프로젝트와 리비전 변수만 사용한다. 입력·패치 해시가 달라지면 실행을 중단한다. 로컬 pytest는 현재 OS 사용자의 권한을 가진다. 사내 EDA 라이선스, 조직별 권한, 처리시간 절감, 실제 회사 사용자 평가는 이 개편에서 검증하지 않았다. 기존 동료 피드백과 이번 자체 회귀·브라우저 검증은 별개다.
