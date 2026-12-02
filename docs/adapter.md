# pytest 소비자 어댑터

이 어댑터는 저장소에 이미 있는 검사 함수에 경계값을 전달하는 독립적인 pytest 함수를 추가한다. 검사 함수가 실제 RTL, 레지스터 모델 또는 장치 드라이버를 호출하고 기대값을 대조해야 한다. 검토자는 `case.toml`이 지정한 함수와 그 함수의 관측 대상을 확인하면 된다.

## 소비자 계약

- `root`는 독립적으로 `python -m pytest`를 실행할 수 있는 신뢰하는 프로젝트 디렉터리다. `file`은 그 아래에 있는 기존 UTF-8 Python 모듈의 상대 경로다. 경로에 심볼릭 링크를 사용할 수 없다.
- 모듈에 동기식 최상위 검사 함수가 정의되어 있어야 한다. 함수는 두 위치 인자 `value`, `accepted`를 받고 관측값이 기대와 다르면 예외를 발생시키거나 `False`를 반환한다. 성공 시 반환값은 `None` 또는 `True`다. 외부 라이브러리를 검사하는 경우 이 모듈에 두 인자를 받는 얇은 함수를 두어 호출한다.
- 각 벡터는 정수 `value`와 불리언 `accepted`를 제공한다. 같은 값·기대는 한 번만 추가하며, 같은 값의 기대가 상충하면 오류를 반환한다. 엔티티와 검사 함수의 조합으로 테스트 이름을 구분한다.

```python
from pathlib import Path
from rdl_testbridge.patching import generate_patch, verify_patch

root = Path('examples/caliptra')
module = 'test_dma_block_size.py'
patch = generate_patch(root, module, 'check_value', 'axi_dma_reg.block_size', [
    {'value': 64, 'accepted': True},
    {'value': 128, 'accepted': False},
])
if patch:
    # Opt in to executing this trusted project's tests.
    receipt = verify_patch(root, module, patch, timeout=60)
    print(receipt['status'], receipt['generated_tests'])
```

## 패치 검토

생성 단계는 검사 모듈의 Python 구문 트리를 읽는다. 제안은 원래 바이트 뒤에 테스트를 추가하는 Git unified diff로 반환된다. 두 Git blob ID로 원본과 결과의 전체 내용을 식별한다. 외부로부터 받은 패치는 검증 시 현재 파일과 추가 함수로 다시 만든 표준 diff와 정확히 일치해야 한다. 같은 제안을 적용한 뒤 다시 생성하면 빈 문자열을 반환한다. 이름이 같고 기존 테스트 본문이 다르면 충돌을 보고한다. 함수 정의와 벡터 형식이 잘못된 경우 `generate_patch`는 `ValueError`를 발생시킨다.

## 실행 영수증

`verify_patch`를 호출하면 Linux/POSIX에서 현재 인터프리터와 설치된 pytest를 사용해 다음을 수행한다.

1. 프로젝트를 독립된 두 임시 디렉터리에 복사한다. 메타데이터, 로컬 가상환경, 캐시와 `node_modules`를 제외한다. 나머지 심볼릭 링크와 특수 파일은 오류 처리한다. 복사 한도는 512 MiB, 100,000개 항목이고 선택한 모듈과 패치 한도는 각각 4 MiB다.
2. 두 번째 복사본에서 `git apply --check`와 `git apply`를 실행하고 완성된 파일 전체를 제안과 대조한다.
3. 원본 복사본과 패치 복사본에서 각각 `python -m pytest`를 실행한다. 수집된 node ID와 실제로 통과·실패·건너뛴 node ID를 두 영수증에 저장한다. 기존 테스트가 모두 통과하고 새 테스트 전부가 추가로 통과했을 때 `passed`를 반환한다. 수집되지 않은 새 테스트와 건너뛴 테스트는 검증 완료에 포함할 수 없다. 원본 실행이 실패하면 해당 결과에서 멈춘다.

`baseline`과 `after`에는 각 pytest 프로세스의 `returncode`, `stdout`, `collected`, `passed`, `failed`, `skipped`가 있다. 실행 전이라면 해당 항목은 `None`이다. 최상위 `status`는 `passed`, `failed`, `error` 중 하나이며 `stage`는 마지막으로 시도한 단계다. 최상위 `returncode`는 검증 자체의 종료 코드다. 시간 초과는 124, 사전 검사 또는 수집 증거 부족은 0이 아닌 값이다. 각 프로세스는 별도 프로세스 그룹에서 실행하며 stdout과 stderr를 합쳐 최근 32 KiB를 보존한다. 테스트는 파일 접근과 도구 실행 권한을 갖는 일반 로컬 코드이므로 신뢰하는 체크아웃에만 실행한다.
