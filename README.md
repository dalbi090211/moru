# moru

A visual node editor for neural networks, with an AI that edits the graph

신경망을 노드로 조립하고 학습시키는 비주얼 에디터. 캔버스에서 노드를 잇고, 핀 타입(텐서
shape)이 안 맞으면 연결이 거부되며, 학습을 돌리면 loss가 흐른다. 그 위에서
"여기 conv 2개 넣어줘" 같은 말로 그래프를 고친다.

![moru 스크린샷](docs/screenshot.png)

위 화면은 "여기 conv 2개 넣어줘" 한 줄에 AI가 Conv2d 둘을 Input과 Flatten 사이에 끼워 넣은
결과다. AI는 PyTorch 코드가 아니라 **편집 command를 뱉고**, 사람이 `적용`을 눌러야 들어간다.
사람이 손으로 조작할 때와 같은 경로를 타므로 shape 검증과 Ctrl+Z가 그대로 붙는다 —
`[32,28,28] → [64,28,28] → [50176]`이 즉시 다시 계산된 게 그래서다.

## 실행

```bash
cd frontend && npm install && npm run tauri dev
```

셸이 sidecar(python)를 알아서 띄우고, 앱을 닫으면 같이 내린다 — **학습이 돌고 있으면
끝날 때까지 기다렸다 내린다.** 툴바의 `열기`로 `examples/mnist_mlp.graph.json`을
불러오면 바로 학습이 돈다.

셸을 빌드하려면 Rust가 필요하다 (`winget install Rustlang.Rustup -e`). Windows에서는
MSVC 빌드 도구와 WebView2 런타임도 필요한데, 둘 다 보통 이미 있다.

### 브라우저로 띄우기

셸 없이도 돈다. 터미널 두 개에 각각:

```bash
# 1. sidecar — 컴파일, 학습, AI. 127.0.0.1:8765
cd backend && uv run python server.py

# 2. 프론트엔드 — 캔버스. 127.0.0.1:5173
cd frontend && npm run dev
```

<http://127.0.0.1:5173> 을 연다. 파일 다이얼로그 대신 브라우저의 파일 선택과 다운로드를 쓴다
(브라우저는 파일의 절대 경로를 안 준다). 이렇게 sidecar를 띄워두면 셸은 그걸 **그대로 쓴다** —
포트를 찔러보고 이미 떠 있으면 새로 안 띄운다.

sidecar 포트(8765)는 `frontend/src/run/runStore.ts`와 `frontend/src-tauri/src/lib.rs`에도
박혀 있다. 바꾸려면 세 군데를 같이 고친다.

코드를 고치면서 띄워두려면 sidecar를 이렇게 쓴다:

```bash
cd backend && uv run uvicorn server:app --reload --port 8765
```

### AI 편집 (선택)

`backend/.env.example`을 `backend/.env`로 복사하고 **둘 중 하나만** 채운다.
아무것도 안 채우면 채팅 패널만 안 되고 나머지는 그대로 돈다.

```bash
# 로컬 모델 — Ollama / LM Studio / llama.cpp
MORU_AI_BASE_URL=http://127.0.0.1:11434/v1
MORU_AI_MODEL=qwen3:8b

# 또는 API 모델
ANTHROPIC_API_KEY=sk-ant-...
```

`MORU_AI_BASE_URL`이 있으면 OpenAI 호환 엔드포인트로, 없으면 Anthropic으로 간다.
로컬 모델은 한 턴에 수십 초~수 분 걸린다 (`MORU_AI_TIMEOUT`, 기본 180초).

## 데이터 드래그 앤 드롭

Tauri 앱 창에 CSV 파일 또는 이미지 데이터셋 폴더를 하나씩 놓는다.
기존 Input/Dataset을 교체하면서 id와 연결을 유지한다. Ctrl+Z로 한 번에 되돌린다.
빈 캔버스라면 Dataset만 추가된다. 모델 노드와 출력 클래스 수는 직접 맞춘다.

- CSV: 헤더 필수. 마지막 열이 클래스 정답이고 나머지는 유한한 숫자 입력이다.
- 이미지: `동물/cat/*.png`, `동물/dog/*.png`처럼 클래스별 하위 폴더를 만든 뒤
  `동물` 폴더를 놓는다. RGB로 읽고 첫 이미지 크기로 맞춘다.
- 학습/검증은 고정 시드로 약 80/20 분할한다. 별도 정규화는 하지 않는다.
- 원본은 복사하지 않고 경로만 그래프에 저장한다. 옮기거나 내용을 바꾸면 다시 놓는다.

Python 코드를 변경한 뒤에는 sidecar도 재시작해야 한다. `tauri dev`를 종료하고 다시
실행한다. 별도로 실행한 sidecar가 있다면 그것도 재시작한다.

## 버전 히스토리

학습을 시작할 때마다 버전이 하나 쌓인다. 왼쪽 패널의 히스토리에서 누르면 그때 그래프가
캔버스로 돌아온다.

```
checkpoints/<run_id>/
  run.json   그래프 + 학습 결과
  model.pt   가중치
```

**그래프와 가중치가 같은 폴더에 쌍으로 들어간다.** 한쪽만 롤백하면 가중치가 안 맞아
무의미해지기 때문이다. 가중치는 에폭 끝마다 저장된다. `checkpoints/`는 커밋하지 않는다
(그래프 JSON은 커밋한다 — 그게 이 프로젝트의 실제 소스코드다).

## 밖에서 만든 모델의 구조 보기

moru로 만들지 않은 PyTorch 모델도 노드로 구경할 수 있다. **읽기 전용이다** — 편집도, 학습 시작·중단도
없다. 툴바의 `모델 구조 보기`로 켜고, 상자를 더블클릭하면 안으로 들어가고, 위쪽 경로로 나온다.

### 허깅페이스 모델

`모델 구조 보기` 화면의 위쪽 칸에 `Qwen/Qwen3-0.6B` 같은 이름이나 모델 페이지 주소를 넣는다.
**가중치는 안 받는다** — `config.json`만 받아 transformers로 크기만 있는 모델을 짓고 한 번 돌린다.
그래서 수백억 파라미터짜리도 몇 초면 나온다. 파일은 `모델 파일 열기`로 연다.

| 연 것 | 나오는 것 |
|---|---|
| 모델 이름, `config.json` | 층 + 연결 |
| `.safetensors` (나뉜 파일은 같이 선택) | 층 목록과 크기만. 이 형식에는 연결 정보가 없다 |

- transformers에 없는 모델(저장소의 파이썬 코드를 실행해야 하는 것)은 열지 않는다.
- 로그인·동의가 필요한 모델은 이름으로 못 연다. `config.json`을 직접 받아 파일로 연다.
- diffusers, GGUF, ONNX는 아직 안 된다.

### 직접 만든 PyTorch 모델

1. `backend/structure.py`의 `Tracer`로 실제 forward를 한 번 돌려 구조 JSON을 뽑는다.
   사용 예는 그 파일 맨 아래 self-check에 있다. torch만 있으면 되므로 모델 쪽 환경에서 돌린다.
2. 그 파일을 `열기`로 열거나, 환경변수로 지정하고 sidecar를 띄운다.

```bash
cd backend && MORU_STRUCTURE=/path/to/model.json uv run python server.py
```

환경변수로 띄우면 학습 진행도 보인다. JSON의 `training_dir` 아래에서 가장 최근
`<런>/metrics.jsonl`을 읽는다. 읽는 파일의 형식은 `backend/external.py` 맨 위에 있다.
구조 JSON에는 로컬 경로가 들어가므로 커밋하지 않는다.

## CLI만으로 학습

UI 없이 그래프 JSON 하나로 돌릴 수 있다.

```bash
cd backend
uv run python train.py ../examples/mnist_cnn.graph.json --check   # 컴파일과 shape만
uv run python train.py ../examples/mnist_cnn.graph.json           # 실제 학습
```

## 검사

프레임워크 없이 전부 `assert`다.

```bash
cd frontend && npm run build && npm run check && npm run lint
cd backend  && uv run python data_check.py   # 임시 CSV/이미지 판별·실제 학습
cd backend  && uv run python compile.py      # shape 대조표
cd backend  && uv run python runs.py         # 런 상태 기계
cd backend  && uv run python history.py      # 버전 저장/목록/삭제
cd backend  && uv run python structure.py    # 모델 구조 추적
cd backend  && uv run python external.py     # 밖에서 도는 학습 읽기
cd backend  && uv run python hub.py          # 허깅페이스 설정 -> 구조 (네트워크 안 씀)
cd frontend/src-tauri && cargo check          # 셸
cd backend  && uv run python -m ai.check     # 프롬프트·스키마 (API 키 불필요)
```

## 스키마를 바꿨다면

`frontend/src/types.gen.ts`는 pydantic에서 나온 자동 생성물이다. **손으로 고치지 않는다.**

```bash
cd frontend && npm run gen:types
```

## 라이선스

Apache-2.0.
