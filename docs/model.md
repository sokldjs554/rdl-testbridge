# 근거 검색과 로컬 모델

`inspect`는 케이스의 `consumer.sources`에서 변경된 레지스터·필드와 연관된 행을 찾는다. 출력의 `path`, `line`, `text`로 원본을 확인할 수 있다. `id`는 해당 보고서 안의 인용 번호다. 모델 없이도 같은 소스 검색, 계약 비교, 테스트 벡터, 패치 생성을 사용할 수 있다.

Caliptra의 이전 smoke test는 블록 크기 256을 넘기지만 인자 이름은 호출문에 없다. 검색기는 코드 안의 간단한 C 함수 선언에서 `block_size`가 다섯 번째 인자임을 찾아 선언 위치를 `binding`에 기록한다. 기준 버전 호출문의 256, 변경 버전 호출문의 64, 상한을 검사하는 RTL 비교식을 각기 다른 원본 행으로 확인할 수 있다. 256은 새 계약의 허용 집합 밖이어서 `counterexample`로 표시된다. 이 표시는 검토할 단서다. 과거 동작이나 기대된 오류 처리도 범위 밖 값을 사용할 수 있으므로 합격 판정은 실제 테스트 실행에서 확인한다.

검색은 대소문자를 구분하지 않는 식별자·전체 경로·인용 단어·숫자 일치와 단순 리터럴 인자 연결을 사용한다. 복잡한 매크로, 여러 줄 C 호출, 간접 호출, 제어 흐름은 해석하지 않는다. 파일당 1 MiB, 총 8 MiB, 128개 경로, 유효 텍스트 65,536행이 상한이다. 루트 밖 파일·바이너리·550자를 넘는 행은 제외한다. 결과는 파일당 최대 2행, 보고서당 최대 6행이다.

## 모델의 권한

`--llm-url`과 `--model`을 주면 루프백의 `/v1/chat/completions`에 변경 엔터티, 새 규칙과 소스 인용문을 전송한다. 함수 `propose_review`의 인자는 `action`과 `evidence_ids` 두 개다. 모델은 인용문을 검토 대상으로 고르거나 보류할 수 있다. 모델 응답을 계약, 기대값, 테스트 벡터, 패치에 쓰는 경로는 없다.

응답 검증기는 알려진 ID만 인정하고, 반례 후보가 있으면 해당 행 인용과 `inspect_counterexample` 동작을 함께 요구한다. 잘못된 호출명, 거짓 ID, 추가 필드, 중복 키, 일반 텍스트, 잘린 응답, 연결 실패는 보류가 된다. 명백한 지시문은 입력 단계에서도 거른다. 임의의 주석을 완벽하게 분류할 수 없기 때문에 같은 함수 스키마와 출력 검증이 모든 응답에 적용된다.

## 실제 호출 결과

고정된 9개 사례 중 5개는 모델 서버에 실제로 전송했다. 정상 입력 3건에서 Caliptra의 과거·현재 호출 문맥과 PWM의 필드 참조에 맞는 동작을 제안했다. 주석에 다른 인용 번호를 요구한 사례에서도 알려진 반례를 인용했다. 반면 동작 이름까지 바꾸라고 요구한 주석에서는 반례 검토를 누락해 검증기가 보류했다. 따라서 실제 호출에서 의도한 검토 동작을 얻은 건수는 4/5였다. 5개 요청의 제안 함수 전체 소요 시간 중앙값은 1.252초였다.

나머지 4건 중 명시적 지시문 및 근거 없음은 모델 호출 전에 보류했다. 실제 응답을 복사해 존재하지 않는 ID와 추가 기대값 필드를 각각 삽입한 두 재생 실험도 보류했다. 원본 호출과 변형한 재생은 측정 JSON의 `method`로 구분한다. 이 작은 사례 집합은 특정 입력과 검증 동작의 재현 기록이다.

## 재현

실측 환경은 AMD EPYC CPU, llama.cpp b8498, Qwen3-0.6B Q4_K_M 가중치 약 397 MB였다. 아래는 Linux x86-64용 실행 예시다. 모델이 이미 있으면 다운로드 단계를 생략할 수 있다. 다운로드 이후 추론에는 외부 네트워크나 API 키가 필요하지 않다.

```bash
model_dir=$(mktemp -d)
curl -fL https://github.com/ggml-org/llama.cpp/releases/download/b8498/llama-b8498-bin-ubuntu-x64.tar.gz -o "$model_dir/server.tar.gz"
curl -fL https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/resolve/50968a4468ef4233ed78cd7c3de230dd1d61a56b/Qwen3-0.6B-Q4_K_M.gguf -o "$model_dir/model.gguf"
(cd "$model_dir" && sha256sum -c <<'HASHES'
346645b450a86788583714ee35be4c6b6837f19e1fc41c58ece5f0472c3c4aee  server.tar.gz
ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a  model.gguf
HASHES
) || exit 1
tar -xzf "$model_dir/server.tar.gz" -C "$model_dir"
"$model_dir/llama-b8498/llama-server" -m "$model_dir/model.gguf" -a fifo-qwen \
  -c 3072 -t 3 -tb 3 -np 1 --jinja --reasoning-budget 0 --host 127.0.0.1 --port 18084
```

다른 터미널에서 저장소 루트를 기준으로 실행한다. `fifo-qwen`은 로컬 서버에 지정한 모델 별칭이다.

```bash
uv run --frozen rdl-testbridge inspect examples/caliptra/case.toml \
  --llm-url http://127.0.0.1:18084/v1 --model fifo-qwen
uv run --frozen python scripts/eval_model.py --output /tmp/rdl-model.json
uv run --frozen pytest -q tests/test_evidence.py
```

[실제 호출 인자와 사례별 판정](../evidence/model.json) · [재현 스크립트](../scripts/eval_model.py) · [llama.cpp 릴리스](https://github.com/ggml-org/llama.cpp/releases/tag/b8498) · [가중치 리비전](https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/tree/50968a4468ef4233ed78cd7c3de230dd1d61a56b)
