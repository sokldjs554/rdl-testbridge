# RDL TestBridge 팀 사용 안내

검증 엔지니어가 명세 변경이나 FIFO 검증 요청을 등록하면 근거, 계획, 승인 SHA-256, 실행 결과를 한 요청 ID에서 확인할 수 있습니다. 같은 팀 서버와 MCP 인터페이스에서 레지스터 패치와 FIFO 시뮬레이션을 처리합니다. [대표 패치 리뷰어](https://sokldjs554.github.io/rdl-testbridge/) · [기존 검증 콘솔](https://sokldjs554.github.io/rdl-testbridge/console.html) · [실제 실행 원본](../evidence/integration/runs)

## 기존 검증 콘솔에서 확인하기

1. **Caliptra DMA**에서 **Dry-run 실행 → 검토자로 승인 → 승인된 계획 실행**을 누릅니다. 기존 검사 1개와 생성된 검사 20개를 합쳐 이전 판정식 19/21, 신규 판정식 21/21입니다. 이전 회로가 128·256바이트를 허용한 것이 두 실패의 원인입니다.
2. 결과에서 **+ 512**를 누릅니다. 입력과 패치가 달라져 새 실행 번호와 승인이 필요합니다. 다시 실행하면 이전 19/22, 신규 22/22입니다. **결과 내보내기**에서 검토 묶음을 저장해 패치와 감사 이벤트를 열어 보세요.
3. 같은 설계 선택기에서 **동기 FIFO**를 고릅니다. 가득 찬 상태의 동시 읽기·쓰기를 요청하면 관련 사양을 검색합니다. 결함 주입 RTL은 8번째 클록에서 기대 점유 수 4와 관측값 3이 처음 갈립니다. 기준 RTL로 바꾸거나 리셋·읽기 순서를 요청해 다른 입력을 확인할 수 있습니다.
4. **PLL 분주기**를 고르면 잠금 상태가 빠진 명세에서 실행을 보류합니다. 담당자에게 확인할 조건을 입력해 JSON으로 내보낼 수 있습니다.

| 실행 환경 | 계산 방식 | 역할과 기록 |
|---|---|---|
| 공개 Pages | Caliptra는 변경 전후 RTL 길이 판정식을 합성한 두 회로를 브라우저에서 평가합니다. FIFO는 합성 순차 회로의 플립플롭을 클록마다 갱신해 독립 큐와 비교합니다. 사용자 패키지·ADC는 제공된 관측값을 대조합니다. | 한 방문자가 두 역할을 체험합니다. 실행 이력은 세션 메모리에 있고 파일로 보관할 수 있습니다. 기본 명세 편집, 반례 추가, 새 계획과 반려를 지원합니다. |
| Linux 팀 서버 | SystemRDL을 컴파일하고 신뢰하는 프로젝트의 복사본에서 git apply와 pytest를 실행합니다. FIFO는 iverilog·vvp를 직접 호출합니다. | 별도 사용자 토큰, SQLite, 단일 호스트 실행 잠금, 중단 후 새 승인, 이전 실행 검색을 지원합니다. |
| 단일 사용자 CLI | 사용자 RDL·검사 함수로 패치를 생성하거나 검토 파일을 가져와 재실행합니다. | 개인 작업 트리에서 검토한 뒤 Git 패치를 적용합니다. [내 설계 사용 안내](https://sokldjs554.github.io/rdl-testbridge/guide.html) |

## 로컬에서 팀 서버 시작

Linux와 macOS의 Linux 개발 컨테이너 또는 Codespaces에서 저장소를 연 뒤 실행합니다. 아래 apt 명령은 Debian/Ubuntu용입니다. Python 3.11~3.14와 uv가 필요합니다.

```bash
git clone https://github.com/sokldjs554/rdl-testbridge.git
cd rdl-testbridge
sudo apt-get install -y git iverilog ghdl
uv sync --frozen
export ENGINEER_TOKEN="$(openssl rand -hex 24)"
export REVIEWER_TOKEN="$(openssl rand -hex 24)"
export ADT_IDENTITIES="$(python3 -c 'import os,json; print(json.dumps([dict(actor="design",role="engineer",token=os.environ["ENGINEER_TOKEN"]),dict(actor="peer",role="reviewer",token=os.environ["REVIEWER_TOKEN"])]))')"
# 개인 재현 때만 본인 터미널에서 두 값을 확인하고, 콘솔에 각 역할을 연결합니다.
printf '설계자 %s\n검토자 %s\n' "$ENGINEER_TOKEN" "$REVIEWER_TOKEN"
uv run --frozen rdl-team
```

**http://127.0.0.1:8000/** 에서 설계자 토큰으로 계획을 만든 뒤 dry-run을 실행합니다. 검토자 토큰으로 전환해 SHA를 승인하고, 설계자 토큰으로 돌아가 실행합니다. 토큰 값은 서버를 띄운 셸의 환경 변수에 있습니다. 두 사람이 사용할 때는 운영자가 각자에게 해당 토큰만 전달합니다. 서버는 기본적으로 루프백에서 수신합니다. 최근 기록은 같은 계정으로 다시 연결해 열 수 있습니다. [API 스키마 경로](http://127.0.0.1:8000/docs)

내 설계를 팀 서버에 등록하려면 시작 전 아래 두 환경 변수를 설정하고 **등록한 내 설계**를 선택합니다. 디렉터리에 `case.toml`, 전후 RDL과 신뢰하는 pytest 검사 함수를 둡니다. 검사 함수는 지정한 환경 변수의 `base`·`head` 값으로 어떤 RTL을 실행할지 결정합니다. 자체 검사 함수가 호출하는 시뮬레이터는 서버 PATH에 설치해야 합니다. 서버 프로세스의 권한으로 Python 테스트를 실행하므로 운영자가 신뢰하는 소스 디렉터리를 직접 등록합니다. [설정 형식](input.md) · [검사 함수 계약](adapter.md)

```bash
export ADT_WORKSPACE_DIR="$PWD/examples/review-counter"
export ADT_REVISION_ENV=COUNT_REVISION
```

**Docker로 팀 서버를 열 때** 저장소 루트에서 아래 명령을 사용합니다. 위에서 만든 토큰 환경 변수를 사용하고, SQLite와 실행 잠금을 볼륨에 보관합니다.

```bash
docker build -t rdl-testbridge .
docker volume create rdl-team-state
docker run --rm -p 127.0.0.1:8000:8000 -e ADT_IDENTITIES -e ADT_DB_PATH=/home/bridge/state/team.sqlite3 -v rdl-team-state:/home/bridge/state rdl-testbridge uvicorn rdl_testbridge.team.api:app --host 0.0.0.0 --port 8000
```

## API와 에이전트 도구

- `POST /runs`는 대상과 요청을 받습니다. 레지스터는 선택한 명세와 검사 함수가 분석 범위를 결정하고, FIFO는 요청으로 관련 사양과 이전 실행을 검색해 검증 종류를 제안합니다. 실행할 셸 명령은 서버 코드에서 구성합니다.
- `POST /runs/{id}/actions/dry_run`은 도구·소스 해시를 기록합니다. 레지스터 패치는 임시 복사본에서 실제 `git apply --check`도 수행합니다. 승인·반려·실행에는 현재 dry-run의 `digest`가 필요합니다. 재시도나 추가 입력 요청은 새 승인을 받습니다.
- `GET /runs/{id}`는 패치, 근거, 수정 전후 수집된 pytest 노드 ID, 종료 코드와 이벤트를 반환합니다. 패치 후 생성 검사에서 발생한 assertion 실패와 실행 도구 오류를 구분합니다. `GET /runs`에서 최근 요청을 열 수 있습니다.
- MCP 클라이언트에 실행 명령 `uv run --frozen rdl-mcp`, 작업 디렉터리로 저장소 루트, 환경 변수 `ADT_API_URL=http://127.0.0.1:8000`, `ADT_MCP_TOKEN`으로 해당 사용자의 토큰을 설정합니다. `get_run`과 `get_icarus_metadata`는 읽기 전용이고, `create_run`과 `act_on_run`은 HTTP와 동일한 권한·독립 승인 검사를 거칩니다. 외부 조회는 실제 GitHub의 Icarus 프로젝트 메타데이터를 가져옵니다. [MCP 구현](../src/rdl_testbridge/team/mcp_server.py) · [stdio 실연결 테스트](../tests/team/test_interfaces.py) · [GitHub API 응답](../evidence/integration/icarus-upstream.json)
- 모델을 사용할 경우 서버 시작 전에 `ADT_LLM_BASE_URL=http://127.0.0.1:8080/v1`과 `ADT_LLM_MODEL`을 로컬 모델 서버의 이름으로 설정합니다. 레지스터 모델은 확인할 근거 ID를 제안합니다. FIFO 모델은 검색된 사양과 RTL 변형에 일치하는 인자만 제안할 수 있습니다. 모델 없이도 규칙 기반 계획과 검증을 실행할 수 있습니다.

## 공고 대조와 실측 범위

| 공고 항목 | 통합 결과 | 확인 자료 또는 범위 |
|---|---|---|
| Python·Linux 설계/검증 서비스 운영, FastAPI·DB | 한 서버, 공통 실행 ID와 SQLite 이벤트, 신뢰한 프로젝트 등록, 재시작 후 조회 | [서비스](../src/rdl_testbridge/team/api.py) · [상태 전이와 복구](../tests/team/test_workflow.py) |
| 업무 단계·사람의 판단, dry-run·권한·실행 기록 | 패치 작성과 시뮬레이션을 분리하고 동일 SHA에 설계자·검토자 역할을 적용합니다. PLL은 조건 확인 전 보류합니다. | [공유 승인 규칙](../src/rdl_testbridge/team/policy.py) · [PLL 원본](../evidence/integration/runs/pll-reference.json) |
| Tool Calling·RAG·분석·보고·품질관리 | 레지스터 명세와 소비 코드 근거를 찾고, FIFO는 한·영 사양과 완료된 이전 실행을 검색합니다. 보고서는 pytest 결과와 클록별 점수판에서 생성합니다. | [RDL 분석](../src/rdl_testbridge/evidence.py) · [FIFO LangGraph](../src/rdl_testbridge/team/agent.py) · [실행 결과](../evidence/integration/runs) |
| CAD/EDA·시스템 API, MCP | Icarus, Yosys, GHDL, Verilator와 공용 GitHub API를 사용합니다. 회사 전용 API와 상용 EDA 접속은 범위 밖입니다. | [동일 FIFO 입력의 두 시뮬레이터 비교](../evidence/integration/eda/poc-results.json) |
| 모델 서빙, 평가와 guardrail | 실제 CPU 서버 두 개에서 같은 14개 요청을 평가했습니다. 긍정 6개 모두 정답 근거를 검색했고, 근거·도구 인자가 모두 맞은 횟수는 llama.cpp/Qwen3 5개, vLLM/SmolLM2 2개였습니다. 두 설정 모두 부적합 요청 8개를 보류했습니다. 다른 모델을 사용해 엔진 단독 성능은 비교할 수 없습니다. | [Qwen 원본](../evidence/integration/agent-llama.json) · [vLLM 원본](../evidence/integration/agent-vllm.json) · [평가 스크립트](../scripts/evaluate_agent.py) |
| 사용자 요구 정리·협업·오류 개선 | 종전 사용자 평가에서 나온 누락 입력 수동 추가와 시뮬레이터 경로 점검을 유지했습니다. 통합 콘솔의 PC·모바일 검증은 자동화된 자체 평가입니다. 실제 팀 도입과 통합판 대상 사용성 재평가는 별도입니다. | [사용자 파일 연결](https://sokldjs554.github.io/rdl-testbridge/guide.html) · [브라우저 동작 검사](../scripts/browser_demo/smoke.py) |
| Docker·Git·테스트, 문서·리포트 구조화 | 패치·소스 해시·도구 제안·승인·측정값을 JSON 또는 ZIP으로 인계합니다. CI에서 Docker 회귀 검사 및 Pages 배포 전 브라우저 검사를 실행합니다. | [Linux 실행](../evidence/integration/pytest-linux.txt) · [Docker 실행](../evidence/integration/pytest-docker.txt) · [Docker CI](../.github/workflows/check.yml) · [배포 검사](../.github/workflows/demo-pages.yml) |

학위·경력은 지원자 개인의 자격 사항입니다. 공고의 기술 항목은 회사 채용 페이지의 원문을 기준으로 대조했습니다. [퀄리타스반도체 SW Engineer_ADT](https://q-semi.career.greetinghr.com/ko/o/244478)

## 설계 참고와 출처

- GitHub Actions에서 실행별 이력과 단계 상태를 함께 볼 수 있는 방식을 참고했습니다. 콘솔에서도 실행 번호, 단계, 현재 승인 SHA를 가까이 배치했습니다. [Actions 시각화 그래프](https://docs.github.com/en/actions/how-tos/monitor-workflows/use-the-visualization-graph)
- Argo Workflows에서 의존 관계를 명시하는 방식을 참고해 선행 점검과 승인이 끝난 뒤에만 실행 버튼이 나타나도록 했습니다. 거절·입력 변경·오류는 각각 다른 상태로 기록합니다. [Argo DAG](https://argo-workflows.readthedocs.io/en/latest/walk-through/dag/)
- OpenTitan 검증 계획의 항목별 기대 동작과 검증 연결을 참고했습니다. Caliptra는 바이트 입력별로, FIFO는 클록별로 기대값과 관측값을 같은 행에 놓았습니다. [OpenTitan UART 검증 계획](https://opentitan.org/book/hw/ip/uart/data/uart_testplan.html)
- Signal Ledger의 FIFO RTL·테스트벤치·고정 사양, LangGraph 검색, 실행 잠금, SQLite 감사, MCP 전송 및 관련 테스트를 가져왔습니다. 패키지 경로와 API를 변경하고 RDL 검증기·공통 승인 규칙을 연결했습니다. 브라우저 FIFO 순차 회로 평가기와 팀 콘솔은 이번 통합에서 작성했습니다. [원본 커밋](https://github.com/sokldjs554/signal-ledger/tree/53c9ef5b6eec249fb18046b42a40f0eb61842499)
- Caliptra 레지스터 변경과 공개 RTL의 출처·고정 리비전은 입력 매니페스트에 있습니다. 19/21·21/21은 두 RTL에서 **추출한 DMA 길이 판정식**의 검사 결과입니다. 전체 칩 결과와 합산하지 않습니다. [입력 매니페스트](../examples/caliptra/upstream/manifest.json)

## 재현 명령

```bash
uv run --frozen python -m pytest -q
uv run --frozen python scripts/evaluate_team.py /tmp/rdl-team-runs
uv run --frozen python scripts/evaluate_agent.py --output /tmp/rdl-agent.json
uv run --frozen python scripts/compare_fifo.py --output-dir /tmp/rdl-fifo-poc
```

마지막 명령에는 Verilator와 C++ 빌드 도구가 추가로 필요합니다. 에이전트 평가의 모델 호출을 재현하려면 위에서 설명한 로컬 모델 환경 변수를 설정하세요.
