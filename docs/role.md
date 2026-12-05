# 퀄리타스반도체 SW Engineer_ADT 직무 대조

지원 요건은 채용 페이지와 GIST 포스터의 SW Engineer_ADT 항목을 기준으로 했다. 개발자 로컬 CLI, 공개 브라우저 작업대, 신뢰한 설계의 pytest를 실행하는 루프백 서버로 구성한다. [작업대 설계와 비교 근거](workbench-design.md) [공식 공고](https://q-semi.career.greetinghr.com/ko/o/244478) · [포스터 게시물](https://www.gist.ac.kr/kr/html/sub06/061202.html?GotoPage=2&mode=V&no=224702)

| 공고 항목 | 구현·검증 | 범위 |
|---|---|---|
| 사내 설계·검증 AI 서비스 개발·운영 | 실제 RDL과 펌웨어·RTL에서 변경 영향을 찾고 테스트로 넘기는 [CLI](../src/rdl_testbridge/cli.py)와 [로컬 모델](model.md) | 독립 프로젝트. 회사 서비스 운영 실적 없음 |
| 작업 단계·규칙·사람 판단 설계 | inspect → prepare → verify. 근거가 부족하면 review, 사용자가 diff를 검토해 적용. [다른 입력과 실패 테스트](../tests/test_cli.py) | 로컬 Git 리뷰 방식 |
| Tool Calling·RAG·분석·품질 관리 | 선택한 소비 파일에서 행을 검색해 모델에 근거로 제공. 구조화된 리뷰 도구 호출을 스키마와 인용 ID로 검증. [구현](../src/rdl_testbridge/evidence.py) · [실제 호출 5회 및 대조군](../evidence/model.json) | 소규모 어휘 검색. 다중 행 C 파서·전사 문서 인덱스 없음 |
| CAD/EDA 및 내부 시스템 연결 | SystemRDL elaboration, Icarus, GHDL, Caliptra Makefile 사용. [DMA](caliptra.md) · [PWM](second-ip.md) | 내부 API 접근과 상용 라이선스 없음 |
| Dry-run·승인·권한·실행 이력 | prepare로 patch를 미리 검토, verify 시 해시와 patch를 다시 대조하고 복사본에서 pytest 실행. [코드](../src/rdl_testbridge/patching.py) · [실행 원본](../evidence/examples) | 작업대는 패치별 실행 승인·채택·반려와 ZIP 이력을 지원한다. 조직 인증·RBAC·중앙 감사 DB는 미구현 |
| 평가·오류 개선·외부 솔루션 PoC | 구형 RTL, 명세 변경, 주석 교란, 근거 부족에 대해 자체 평가. 아래 PeakRDL-check 비교 | 실제 검증 엔지니어 참여·운영 지표 없음 |
| Python 시스템 개발·Linux | 파일 입력 검증, 파서, 프로세스 제한, Git patch 적용·검증. [테스트](../tests) | Python 3.11 이상, Linux |
| LLM 앱과 협업·요구 정의 | 선택적 온프레미스 모델과 공개 회귀 재현. 사용자가 업무 범위와 방향을 선택 | 사용자 협업 성과·학위·경력 연수는 본인이 증빙할 사항 |
| MCP 및 기존 시스템 도구화 | 타입이 명시된 로컬 모델 도구와 EDA 어댑터 | MCP 서버 없음. 기존 테스트를 실행하는 단일 사용자 작업에 집중 |
| LangGraph와 인간 검토 | 단계 및 판단 분기를 CLI와 코드로 구현. 새 테스트를 적용할지는 리뷰어가 결정 | LangGraph 미사용 |
| 평가·로그·권한·가드레일 | 인용 ID 검증, 원본 해시, 통과·실패·누락 node ID 추적. [테스트](../tests/test_patching.py) | 테스트 자체는 신뢰하는 프로젝트에서만 실행 |
| 온프레미스 서빙·FastAPI·DB | CPU llama.cpp + Qwen3-0.6B로 실측. [재현](model.md) | 루프백 HTTP 서버는 Python 표준 라이브러리로 구현했다. FastAPI·DB·GPU vLLM은 이 프로젝트 범위 밖이다 |
| Docker·Git·테스트 협업 | [Dockerfile](../Dockerfile) · [CI](../.github/workflows/check.yml) · [실제 사례 재실행](../scripts/check_examples.py) | 오프라인 컨테이너에서 테스트 실행 가능 |
| 비정형 문서 구조화·EDA 경험 | 서술형 RDL 설명에서 지원하는 규칙만 추출. enum과 구조 속성 변경도 함께 비교. [파서와 규칙](../src/rdl_testbridge/spec.py) · [검증](../tests/test_spec.py) | 설명의 임의 자연어 의미나 전체 설계 정확성은 판정하지 않음 |

## 같은 과제로 비교한 외부 도구

PeakRDL-check 0.3.0을 Caliptra의 두 변경에 실행했다. #1369와 #1534에서 모두 `DESC-CHANGED`, `documentation: 1`을 반환했다. 전자는 실제 블록 크기 제약을 바꾸고, 후자는 다른 필드 설명 속 참조명만 정정한다. 같은 두 입력에서 TestBridge가 명시적으로 연결한 DMA 검사 함수에는 각각 테스트 패치 1개와 0개가 생성됐다. PeakRDL-check는 레지스터 차이를 분류하며 이 비교에서는 테스트 생성·시뮬레이션을 수행하지 않는다. 두 PR로 일반 정확도나 처리 시간 우위를 추정할 수 없다. [도구](https://github.com/chrismcdev/PeakRDL-check) · [실행 원본](../evidence/peakrdl)

```sh
uvx --from peakrdl-check==0.3.0 peakrdl-check diff --base examples/caliptra/upstream/base/axi_dma_reg.rdl --head examples/caliptra/upstream/head/axi_dma_reg.rdl --format json -o /tmp/behavior.json
uvx --from peakrdl-check==0.3.0 peakrdl-check diff --base examples/caliptra/upstream/docs-base/axi_dma_reg.rdl --head examples/caliptra/upstream/docs-head/axi_dma_reg.rdl --format json -o /tmp/description.json
```
