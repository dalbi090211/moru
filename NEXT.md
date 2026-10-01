# 현재 상태

빌드 순서 **1~9번 + 11번 완료**, 다음은 **10번 (데이터 드래그 앤 드롭)**.
**10번과 11번의 순서를 바꿨다** — 브라우저는 드롭된 파일의 절대 경로를 안 준다.
셸이 먼저 붙어야 10번이 성립한다.

```bash
cd frontend && npm run build && npm run check && npm run lint
cd backend  && uv run python compile.py          # 자체 점검 + shape 대조표
cd backend  && uv run python runs.py             # 런 상태 기계 + 히스토리 배선 자체 점검
cd backend  && uv run python history.py          # 버전 저장/목록/삭제 자체 점검
cd frontend/src-tauri && cargo check              # 셸 (rustup 필요)
cd backend  && uv run python -m ai.check         # 프롬프트 조립 + 출력 스키마 (키 불필요)
cd backend  && uv run python train.py ../examples/mnist_cnn.graph.json --check
```

전부 초록인 상태에서 시작할 것.

AI 편집은 **로컬 모델**과 **API 모델** 둘 다 된다. `backend/.env.example`을
`backend/.env`로 복사해서 한쪽만 채우면 된다 — `MORU_AI_BASE_URL`이 있으면 OpenAI 호환
(Ollama / LM Studio / llama.cpp), 없으면 anthropic이다. sidecar만 읽으므로 프론트 번들에는
안 들어간다. 아무것도 안 채우면 `/ai/edit`만 503을 돌려주고 나머지 앱은 그대로 돈다.

```bash
# 로컬 (구조 편집 검증용)
MORU_AI_BASE_URL=http://127.0.0.1:11434/v1
MORU_AI_MODEL=qwen3:8b

# API (진단 요청용 — 출력 샘플 이미지가 붙으면 이쪽이 필요하다)
ANTHROPIC_API_KEY=sk-ant-...
```

앱은 **셸로 띄우면 하나로 끝난다**. sidecar는 셸이 알아서 띄운다 (11번):

```bash
cd frontend && npm run tauri dev
```

브라우저로 띄우는 길도 그대로 살아 있다. 둘을 각각 올린다:

```bash
cd backend  && uv run python server.py   # 127.0.0.1:8765
cd frontend && npm run dev               # 127.0.0.1:5173
```

고치면서 띄워둘 땐 `uv run uvicorn server:app --reload --port 8765`. 이렇게 띄워두면
셸은 그걸 **그대로 쓴다** (포트를 찔러보고 떠 있으면 안 띄운다). 실행·설정은 README에도 적어뒀다.

---

## 완료된 것

| # | 항목 | 어디 |
|---|---|---|
| 1 | pydantic 스키마 → `nn.Module` 컴파일러, MNIST 학습 | `backend/schema.py`, `compile.py`, `train.py` |
| 2 | `NODE_SPECS` + `BaseNode` + 캔버스 | `frontend/src/nodes/`, `Canvas.tsx` |
| 3 | `graphStore` + command + zundo | `frontend/src/graph/commands.ts`, `graphStore.ts` |
| 4 | shape 추론 + `isValidConnection` | `frontend/src/graph/shapes.ts` |
| 5 | Inspector (spec에서 폼 자동 생성) | `frontend/src/panels.tsx` |
| 6 | 패널 레이아웃 | `App.tsx` — **flex 3단. dockview 아님** |
| 7 | WS + 학습 metric 스트리밍 + 차트 | `backend/server.py`, `runs.py`, `frontend/src/run/` |
| 8 | 채팅 패널 → AI 편집 | `backend/ai/`, `frontend/src/ai/` |
| 9 | 버전 히스토리 (그래프+가중치 쌍) | `backend/history.py`, `frontend/src/run/HistoryPanel.tsx` |
| 11 | Tauri 셸 (sidecar 관리, 파일 다이얼로그) | `frontend/src-tauri/src/lib.rs`, `frontend/src/platform.ts` |

노드 6종: input, conv2d, relu, maxpool2d, flatten, linear.
`examples/mnist_mlp.graph.json`, `mnist_cnn.graph.json` 둘 다 UI에서 열리고 학습도 된다.

### 6번은 축소판이다

dockview/react-mosaic 없이 그냥 flex 4단(라이브러리 · 캔버스+차트 · Inspector · 채팅)이다.
패널을 떼어내거나 재배치할 수 없다. 7번 차트는 캔버스 아래 고정 높이, 8번 채팅은 오른쪽 끝
고정 폭으로 붙였고 아직 버틴다. **창을 나누고 싶어지는 순간** dockview를 도입한다 —
좁은 화면에서 4단이 먼저 깨질 것이다.

### 7번은 이렇게 생겼다

**런은 서버가 소유하는 객체다.** WS는 구독 채널일 뿐이라 새로고침하거나 앱을 닫았다 와도
학습이 계속 돈다. 시작/중단은 HTTP(`POST /runs`, `POST /runs/{id}/stop`)라서
런이 특정 연결에 묶이지 않는다.

- 동시 런 **1개**만 허용. 돌고 있으면 409.
- **재연결하면 스냅샷 한 번**(`{type:"snapshot"}`)이 전부다. 놓친 구간은 다시 안 보낸다 —
  차트는 그 마지막 한 점에서 이어 그린다. 서버는 metric 이력을 보관하지 않는다.
- 끝난 런은 메모리에만 남는다. 서버를 재시작하면 사라진다.
- **학습 전 서버 쪽 최종 검증은 `POST /runs` 핸들러 안에 있다.** 그래프가 안 맞으면
  런이 생기기 전에 400이 온다 — 반쯤 돌다 죽는 런이 안 생긴다.
  `/compile` 엔드포인트를 따로 두지 않는다: 편집 중 검증은 캔버스의 shape 추론이
  이미 하고 있어서 왕복이 늘 이유가 없다.
- **런은 자기가 돌고 있는 그래프를 들고 있다**(`Run.graph`, 스냅샷에 실려 나간다).
  캔버스가 보낸 JSON 그대로다 — pydantic으로 되덤프하면 기본값이 채워져서
  편집하지도 않은 그래프가 "런과 다름"으로 보인다. 9번의 체크포인트 페어링도 이걸 쓴다.

파일 배치:

| 어디 | 뭘 아는가 |
|---|---|
| `backend/train.py` | 학습 루프 하나. CLI와 서버가 같은 `train(g, on_event, should_stop)`을 쓴다 |
| `backend/runs.py` | 런 객체 + 실행부 경계. FastAPI도 WS도 모른다 |
| `backend/server.py` | HTTP/WS 글루. torch를 모른다 |
| `frontend/src/run/runStore.ts` | 구독 + 런 상태. **zundo 없음** |
| `frontend/src/run/LossChart.tsx` | uPlot. React 렌더 사이클 밖 |

### 8번은 이렇게 생겼다

**AI는 command JSON을 뱉는다.** PyTorch 코드도, 그래프 전체도 아니다 (CLAUDE.md 1번).
사람의 GUI 조작과 AI 편집이 같은 `applyCommand`를 타므로 검증·undo·히스토리가 공짜로 붙는다.

- **`Command` 유니온이 pydantic으로 옮겨졌다** (`backend/commands.py` → `types.gen.ts`).
  AI에게 주는 출력 스키마와 프론트가 적용하는 타입이 같아야 해서, 손으로 두 벌 두면
  AI 편집이 조용히 깨진다. op를 추가하면 `npm run gen:types` 후 `applyCommand`에서 컴파일 에러가 난다.
- 출력은 `messages.parse(output_format=Reply)`로 **스키마가 강제된다**. 안 그러면 계속 깨진다.
- **적용하지 않고 후보를 돌려준다.** 애매한 요청이면 2~3개, 명확하면 1개, 편집이
  필요 없으면 0개 (CLAUDE.md 9번). 고르는 건 사람이고, 한 후보의 command 전부가
  `run(...cmds)` 한 번으로 들어가 **Ctrl+Z 한 번에 통째로** 되돌아간다.
- 거부된 후보의 이유는 `graphStore.error`에 담겨 채팅 패널에 뜬다 (사이클, 중복 id, shape 불일치).
- 프롬프트에 그래프 + 추론된 shape + **마지막 학습 결과**를 같이 넘긴다. 컴파일이 안 되는
  그래프면 그 오류도 재료로 넘긴다 — "고쳐줘"가 바로 그 상태에서 온다.
- **provider는 둘이다.** `MORU_AI_BASE_URL`이 있으면 OpenAI 호환 `/chat/completions`,
  없으면 anthropic(`claude-opus-5`). `MORU_AI_MODEL`은 양쪽 모두에 먹는다.
  호출은 `asyncio.to_thread`로 보낸다 (둘 다 동기라 이벤트 루프를 막으면 metric 스트림이 끊긴다).
- **OpenAI 호환 쪽은 `openai` SDK를 안 쓴다.** 127.0.0.1로 POST 한 번이라 urllib로 충분하다.
  원격 모델이나 스트리밍이 필요해지면 그때 SDK로 간다.
- **스키마를 반드시 같이 보낸다** (`response_format.json_schema`). 로컬 모델은 강제하지 않으면
  JSON이 계속 깨진다. 그래도 `<think>...</think>`와 ```` ```json ```` 울타리는 자주 붙어서
  `_parse_reply`가 벗긴다 — 안 벗기면 "스키마 불일치"로 보이지만 JSON은 멀쩡하다.

| 어디 | 뭘 아는가 |
|---|---|
| `backend/commands.py` | 편집 명령 타입. **코어다** — ai/를 떼어내도 남는다 |
| `backend/ai/agent.py` | 프롬프트 + provider 분기. 코어는 이 패키지를 import하지 않는다 |
| `backend/ai/openai_compat.py` | OpenAI 호환 `/chat/completions` 어댑터 (urllib, 의존성 0) |
| `frontend/src/ai/sessionStore.ts` | 대화 + 후보 적용. **zundo 없음** |
| `frontend/src/ai/ChatPanel.tsx` | 채팅 UI. 후보를 보여주기만 하고 적용은 사람이 누른다 |

### 9번은 이렇게 생겼다

**런 하나 = 버전 하나.** 매 편집마다 버전을 만들지 않는다 — 그건 zundo가 이미 하고 있다(100칸).
학습을 시작한 그래프만 디스크에 남는다.

```
checkpoints/<run_id>/
  run.json   Run.snapshot() + created. 그래프가 이 안에 있다.
  model.pt   state_dict
```

**쌍이 어긋날 자리가 구조적으로 없다** — 같은 run_id 디렉터리에 같은 런이 둘을 쓴다.
`checkpoints/`는 이미 gitignore에 있다. 이게 "끝난 런이 서버 재시작에 사라진다"도 같이 닫았다.

- 인덱스 파일도 DB도 없다. 목록은 `checkpoints/*/run.json` glob이다.
- `run.json`은 **런이 시작할 때 한 번, status가 바뀔 때마다 한 번** 쓴다. metric마다 쓰면
  초당 수십 번 디스크다. status 이벤트에 `last`가 실려 나가므로 최종 loss/acc는 남는다.
- 가중치는 **에폭 끝마다** 덮어쓴다. 중단/크래시는 마지막 에폭 가중치가 남고, 1에폭도 못
  끝낸 런은 가중치가 없다(목록의 `●pt` 표시가 없다).
- `GET /history`가 **그래프까지 실어 보낸다.** 복원에 두 번째 왕복이 필요 없다.
- **복원은 command가 아니라 `loadGraph`다.** 그래프 전체 교체를 command로 표현하려 들지 말 것
  (loadGraph가 이미 command 경로로 통째 교체를 하고 undo 한 칸으로 들어간다).
- 서버가 런 도중 죽으면 `run.json`에 `status: "running"`이 얼어붙는다. 목록은 그게 현재 런이
  아니면 `interrupted`로 보고한다 — 디스크를 고치지는 않는다.
- 돌고 있는 런은 삭제 거부(409). 삭제는 그래프와 가중치를 **함께** 지운다.
- `run_id`는 URL path에서 그대로 들어온다. `history._dir`이 `isalnum()`으로 막는다 —
  `../..`가 `rmtree`까지 가면 안 된다.

| 어디 | 뭘 아는가 |
|---|---|
| `backend/history.py` | 디스크 배치. torch도 FastAPI도 Run 클래스도 모른다 (snapshot dict만 받는다) |
| `backend/runs.py` | 언제 저장하는가. 3줄 — start, status 이벤트, 실행부에 ckpt 경로 |
| `backend/train.py` | `ckpt=` 받으면 에폭 끝에 `torch.save`. 그래프는 안 쓴다 |
| `frontend/src/run/HistoryPanel.tsx` | 목록 + 열기 + 삭제. **zustand 스토어 없음** (useState) |

### 11번은 이렇게 생겼다

**셸은 sidecar 프로세스와 파일 다이얼로그만 안다.** 그래프도 학습도 모른다.
셸이 그래프를 알기 시작하면 브라우저로 띄우는 길이 조용히 죽는다.

- **`npm run tauri dev` 하나면 된다.** 셸이 `uv run python server.py --die-with-parent`를
  자식으로 띄운다. PyInstaller로 안 묶는다 — torch+CUDA는 3GB다.
- **이미 떠 있으면 안 띄운다.** 127.0.0.1:8765를 TcpStream으로 찔러보고 열려 있으면 그대로
  쓴다(stdlib, 의존성 0). `uvicorn --reload`를 손으로 띄워두고 고치는 워크플로가 안 깨진다.
- **앱이 죽으면 sidecar도 죽는다. 단, 학습 중이면 끝나고 죽는다.** 셸이 쥔 stdin 파이프가
  닫히는 걸 sidecar가 EOF로 본다(`server.py:die_with_parent`). Windows에서 자식은 부모를
  안 따라 죽고 `uv run`이 중간에 끼어 있어서 uv를 죽여도 python이 고아로 남는다 —
  Job Object(윈도우 전용 unsafe)보다 이쪽이 싸다. 학습 중에 안 죽이는 건 런이 서버 소유라서다
  (CLAUDE.md 11번). 앱을 다시 띄우면 찔러보기가 그 sidecar를 찾아 그대로 쓴다.
- **fs 플러그인을 안 쓴다.** 사용자가 고른 경로를 scope에 넣는 설정이 `std::fs` 두 줄보다
  비싸다. 다이얼로그도 Rust에서 띄우므로 capabilities(JS 권한)도 건드릴 게 없다.
- **브라우저 경로를 지우지 않았다.** `platform.ts`의 `isTauri()` 하나로 갈린다.
  구현이 둘이라 만든 분기다 — 셸에서만 되는 앱이 되면 지금까지의 검증 방법이 전부 죽는다.
- 드롭된 **그래프 JSON은 창에 떨어뜨리면 열린다**. 10번은 같은 입구(`onFileDrop`)에서
  경로를 sidecar로 넘기면 된다.

| 어디 | 뭘 아는가 |
|---|---|
| `frontend/src-tauri/src/lib.rs` | sidecar 띄우기/찔러보기 + 다이얼로그 3개(`open_graph`, `save_graph`, `read_graph`) |
| `backend/server.py:die_with_parent` | stdin EOF를 보고 나간다. 학습 중이면 끝나고 나간다 |
| `frontend/src/platform.ts` | 셸/브라우저 분기. 호출하는 쪽은 분기를 모른다 |

---

## 깨면 안 되는 것

새 세션이 무심코 되돌리기 쉬운 것들. 전부 이유가 있어서 그렇게 돼 있다.

- **그래프 편집은 `applyCommand`만 거친다.** 스토어 직접 수정 금지. AI 편집(8번)이 같은 길을 타야 한다.
- **`placeNew`는 노드 객체를 제자리에서 고치지 않는다.** `applyCommand`가 draft에 밀어넣은
  노드는 바깥에서 온 얼린 객체일 수 있어서 `n.ui = ...`가 "object is not extensible"로 터진다.
  좌표를 Map에 모았다가 `g.nodes`를 통째로 갈아끼운다.
- **`types.gen.ts`는 손으로 고치지 않는다.** 스키마를 바꿨으면 `npm run gen:types`.
- **shape 공식은 `compile.py`와 `shapes.ts` 양쪽에 있다.** 한쪽만 고치면 캔버스에서는 연결되는데 학습이 터진다.
  `examples/shape_cases.json`을 양쪽 테스트가 같이 돌리므로, 공식을 바꾸면 그쪽 테스트가 먼저 깨진다.
- **RF 노드 객체를 매 렌더 새로 만들지 않는다.** `measured`를 잃으면 React Flow가
  전부 `visibility:hidden`으로 그렸다가 다시 잰다 = 캔버스 깜빡임. `graph/rf.ts:syncRFNodes`가 껍데기를 물려준다.
- **선택 상태는 React Flow가 소유한다.** 우리가 또 들면 두 벌이 어긋난다.
- **`handleSet` debounce는 안 쓴다.** 시간 창이 편집의 성격을 구분하지 못해서 별개 편집을 한 칸으로 합친다.
  드래그는 `onNodeDragStop`에서 `move_node` 한 번으로 막는다. (CLAUDE.md 8번에 반영됨)
- **zundo `equality: shallow`.** 없으면 그래프와 무관한 필드 변경까지 undo 한 칸을 먹는다.
- **`graphStore`에만 zundo를 건다.** `runStore`에는 절대 걸지 말 것.
- **metric은 React 상태에 들어가지 않는다.** `runStore`의 `series` 버퍼에 쌓고 rAF가 uPlot에
  직접 넣는다. 편해 보인다고 `useRunStore`에 loss를 넣으면 초당 수십 번 리렌더가 돌아 캔버스가 멈춘다.
  `runStore.check.ts`가 "metric이 스토어를 안 건드린다"를 검사한다.
- **런 상태를 WS 연결이나 프로세스에 묶지 않는다.** 구독은 끊겼다 붙어도 되고 여러 개여도 된다.
  런의 진실은 서버의 `runs._current`다.
- **학습 실행부는 `runs.py`의 `_EXECUTOR` 한 줄 뒤에 있다.** "로컬 스레드에서 돈다"는 가정을
  다른 데 박지 말 것. 나중에 런 단위 분산(워커 여러 대)으로 갈아끼울 자리다.
- **`Command`를 TS에서 손으로 쓰지 않는다.** `backend/commands.py`가 진실 공급원이고
  `types.gen.ts`는 생성물이다. AI에게 주는 출력 스키마와 같은 것이어야 한다 — 두 벌이 되면
  AI가 뱉은 op를 프론트가 모르는 상태가 조용히 생긴다.
- **AI 레이어는 한 방향 의존이다.** `ai/` -> 코어만 있고 반대는 없다. `backend/ai/`와
  `frontend/src/ai/`를 통째로 지워도 에디터와 학습이 돌아야 한다 (오픈코어 여지, CLAUDE.md 10번).
- **AI 편집도 `run(...cmds)`를 탄다.** 스토어를 직접 만지는 지름길을 만들지 말 것.
- **command는 이미 원하는 상태면 no-op으로 통과한다** (CLAUDE.md 1번). 같은 엣지 재연결,
  없는 엣지 끊기는 조용히 지나간다. AI가 의도를 중복 서술해도 트랜잭션이 안 깨지게 하려는 것이다.
  **거부를 되살리지 말 것** — 대신 사이클·다중입력·없는 노드·없는 파라미터는 그대로 던진다.
  `commands.check.ts`와 `shapes.check.ts`가 이 구분을 둘 다 검사한다.
- **셸은 그래프를 모른다.** 셸에 그래프 지식이 들어가는 순간 브라우저로 띄우는 길이 죽고,
  그러면 지금까지의 검증 방법(브라우저 자동화 포함)이 전부 같이 죽는다.
- **`platform.ts`를 우회해서 `invoke`를 직접 부르지 않는다.** 브라우저에서 터진다.
- **sidecar를 띄우기 전에 포트를 찔러본다.** 이게 없으면 `uvicorn --reload`를 띄워둔 채
  앱을 켤 때마다 포트 충돌이 난다.
- **버전은 런 단위다. 그래프와 가중치는 같은 폴더에 쌍으로 들어간다.** 한쪽만 다른 데로
  옮기면 롤백해도 가중치가 안 맞는 사태가 돌아온다 (CLAUDE.md 알려진 함정).
- **`run.json`을 metric마다 쓰지 않는다.** status가 바뀔 때만이다. 편해 보인다고 `Run.apply`
  전체에 걸면 초당 수십 번 디스크를 때린다.
- **버전 복원은 `loadGraph`다.** 스냅샷 교체를 command로 표현하려 들지 말 것.
- **`train()`은 한 벌뿐이다.** 서버가 자기 루프를 따로 가지면 CLI에서 되는 게 UI에서 안 된다.
- **학습 중 그래프 편집을 막지 않는다.** 학습 도는 중에도 AI한테 "이거 고쳐줘"를 할 수 있어야
  한다(8번). 돌고 있는 런은 시작 시점 그래프로 끝까지 가고, 편집은 다음 런부터 반영된다.
  그 어긋남은 차트 헤더의 "그래프 편집됨" 배지가 말해준다 (`runStore.useDrifted`).
  **`modelKey`는 `ui` 좌표를 뺀다** — 노드를 끌어 옮긴 건 모델이 달라진 게 아니다.

---

## 브라우저 자동화로 이 앱을 볼 때

자동화가 여는 탭은 `document.visibilityState === "hidden"`이고 **rAF가 초당 0프레임,
ResizeObserver가 영영 안 울린다.** 그래서 새 노드가 `measured`를 못 받아
`visibility:hidden`으로 멈추고, `nodesInitialized`가 false라 `fitViewQueued`가 안 풀리고,
handleBounds가 없어 연결 히트테스트도 실패한다. React Flow 버그가 아니다.

- **상태를 읽기 전에 스크린샷을 한 번 찍어라.** 프레임이 강제로 돌면서 전부 정상화된다.
- 핀 드래그는 `computer`의 `left_click_drag`(한 번에 끝나는 드래그)로는 8px 핸들을 못 맞춘다.
  `mousedown` → `mousemove` ×10 → `mouseup`으로 쪼개면 붙는다. RF 핸들은 `onMouseDown` +
  document `mousemove/mouseup`이라 합성 이벤트로 충분하다.
- 파일 열기는 네이티브 창을 못 여는 대신 `DataTransfer`로 `input[type=file].files`를 채우고
  `change`를 쏘면 실제 `onOpen` 경로를 그대로 탄다.

---

## 알려진 구멍

- 파라미터 값 검증이 클라이언트에 없다 (zod 미설치). spec의 `min`만 본다. 최종 검증은 pydantic.
- **command 레이어는 여전히 shape을 거부하지 않는다.** 트랜잭션 중간 상태가 일시적으로
  안 맞을 수 있어서다. AI가 shape이 안 맞는 편집을 내면 그대로 들어가고 노드가 빨개진다.
  구조(사이클·중복 id·다중 입력)는 거부되므로 최악은 아니고, 학습 시작할 때 서버가 또 잡는다.
  그래도 후보를 누른 순간 캔버스가 빨개지는 건 나쁜 경험이다 — 적용 전에 `connectionError`로
  미리 걸러 "이 후보는 shape이 안 맞는다"를 보여주는 게 다음 개선이다.
- **로컬 경로는 끝까지 돈다. 남은 건 모델 품질과 프롬프트다.** Ollama 0.35 실측:

  | 모델 | 한 턴 | 결과 |
  |---|---|---|
  | `qwen2.5:3b` | 8~10초 | 스키마는 통과, 내용은 엉망. 앱이 전부 거부 |
  | `qwen3:8b` | 36~130초 | 구조는 맞는다. `insert_nodes`를 쓰고, 결정적 요청엔 후보 1개, 애매한 요청엔 3개 |

  첫 요청의 수십 초는 Ollama 콜드 로드다. **스키마는 범인이 아니다** — 8.4KB에 `$defs`
  16개지만 3b가 그걸로 1.5초에 뱉는다.

- **8b가 `insert_nodes` 뒤에 중복 배선을 덧붙이는 문제는 닫혔다.** 프롬프트로 막으려다
  절반만 먹어서(세 후보 중 하나) command 레이어를 멱등하게 바꿨다. 지금은 모델이
  `disconnect`/`connect`를 덧붙여도 후보가 그대로 적용된다. 거부는 안 풀렸다 —
  3b가 내던 `set_param key="shape"`과 다중입력은 여전히 튕긴다.
- **학습 설정(epochs/lr/batch_size)을 바꾸는 command가 없다.** 프롬프트에 "못 바꾼다"를
  적어서 모델이 `set_param id="train"`을 시도하는 건 멈췄다(후보 0개 + 안내 메시지).
  정말 바꾸고 싶으면 `set_train` op를 만들어야 한다 — 아직 안 만들었다.
- **Anthropic 경로는 응답을 받아본 적이 없다.** 키 인증·모델 접근까지 통과하고 크레딧
  부족으로 막혔다. 크레딧이 생기면 `messages.parse`의 `parsed_output`이 `Reply`로 풀리는지
  한 번 확인할 것.
- **타임아웃이 로컬 경로에만 있다** (`MORU_AI_TIMEOUT`, 기본 180초). anthropic 경로와
  프론트엔드에는 없다 — 느리면 "생각 중…"이 계속 떠 있고 취소도 못 한다.
  로컬 모델은 한 턴에 2분을 넘기므로 취소 버튼이 곧 필요해진다.
- **대화는 새로고침하면 사라진다.** `sessionStore`는 메모리에만 있다.
- 지난 대화는 마지막 10턴만 모델에 넘긴다. 후보 JSON은 안 넘긴다 (말만).
- **로컬 모델(ollama)은 아직 없다.** API 모델뿐이다. 붙일 때 GPU 경합을 봐야 한다 —
  `runStore`의 `run.status === "running"`이면 API로 넘기거나 LLM을 언로드한다.
- **출력 샘플 이미지가 없다.** "화질 깔끔하게" 같은 진단 요청에 loss·acc 숫자만 넘어간다.
  체커보드·뿌연 출력·정규화 불일치는 숫자만으론 구분이 안 된다 (CLAUDE.md 9번).
  sidecar가 샘플을 PNG로 뽑아 주면 `ai/agent.py:_context`에 얹으면 된다.
- 자동 배치는 깊이×세로 한 칸짜리다. Inception 브랜치가 굵어지면 겹친다 → dagre.
  `loadGraph`는 `autoLayout`, command 경로는 `placeNew`가 받는다. **둘 다 좌표가 이미 있으면
  안 건드린다.** `placeNew`는 새 노드를 상류의 가장 가까운 '놓인' 노드 아래에 놓고 그 아래
  체인을 밀어낸다 — 중간 삽입이 앞뒤 사이에 끼는 모양이 된다.
- **OS 키체인이 없다.** API 키는 `backend/.env`에만 있다(gitignore됨). 셸이 자식 env에
  `ANTHROPIC_API_KEY`를 꽂아주면 되는데, 키를 입력받는 설정 UI가 같이 필요해서 미뤘다.
- **인스톨러가 없다.** `tauri build`를 안 돌려봤다. 남한테 건넬 일이 생기면 그때
  `backend/*.py`를 리소스로 넣고 첫 실행에 `uv sync`를 돌리는 부트스트랩이 같이 필요하다.
  지금 `backend_dir()`은 `CARGO_MANIFEST_DIR` 기준이라 **빌드한 소스 트리에서만 돈다.**
- **네이티브 다이얼로그와 드롭은 손으로만 확인된다.** 네이티브 창이라 자동화가 못 누른다.
  셸 자체(띄우기·재사용·따라 죽기)는 프로세스 트리로 검증했다.
- 포트 8765는 세 군데(`server.py`, `runStore.ts`, `lib.rs`)에 박혀 있다. 충돌은 셸의
  찔러보기가 가리지만, 바꾸려면 세 군데를 같이 고쳐야 한다.
- Tauri가 네이티브 드롭을 켜면 **웹뷰의 HTML5 DnD가 Windows에서 죽는다.** 지금 코드는
  HTML5 DnD를 안 쓴다(확인함). 필요해지면 `dragDropEnabled: false`와 맞바꿔야 한다.
- 다입력 노드(Add/Concat)가 없다. 노드당 입력 1개를 스키마·컴파일러·command가 모두 가정한다.
  GoogLeNet/ResNet을 하려면 여기부터 손대야 한다 (빌드 순서와 별건).
- **가중치를 아직 아무도 읽지 않는다.** 쌍으로 저장만 한다 — 이어 학습/파인튜닝/추론
  엔드포인트가 없다. 붙일 자리는 `POST /runs`에 `resume_from: <run_id>`이고, 그때
  shape 호환 검사도 같이 필요하다(지금은 안 한다).
- **버전 목록이 그래프를 다 실어 온다.** 런이 수백 개가 되면 페이지네이션이나
  그래프 제외가 필요하다. 지금은 레코드가 수 KB다.
- **`torch.save`가 학습 스레드에서 동기로 돈다.** MNIST급은 수 ms라 안 보이지만 모델이
  커지면 에폭 경계가 눈에 띈다 — 그때 별 스레드로 뺀다.
- **버전에 이름을 못 붙인다.** 시간과 최종 loss/acc로만 구분한다. 라벨이 필요해지면
  `run.json`에 `label` 한 칸 추가 + PATCH 하나.
- **노드 위 gradient norm / loss 오버레이 없음.** `BaseNode`가 이미 `data.shape`/`data.error`를
  받아 그리므로 같은 자리에 얹으면 된다. metric은 `run/runStore.ts`의 `series`에 이미 흐른다.
- 차트는 loss와 epoch 끝 accuracy 두 줄뿐이다. 축 두 개(왼쪽 loss, 오른쪽 acc) 고정.
- WS 구독자 큐가 무제한이다. 느린 구독자가 메모리를 먹는다 — 상대가 localhost라 놔뒀다.

---

## 다음: 10번 — 데이터 드래그 앤 드롭

11번이 경로를 주기 시작했으므로 이제 성립한다. `platform.ts`의 `onFileDrop`이 절대 경로를
주고, UI는 **그 경로만** sidecar로 넘긴다. 타입 추론(폴더+이미지 → ImageFolder, csv → tabular)은
sidecar가 한다 — UI가 데이터를 직접 읽으면 대용량에서 죽는다 (CLAUDE.md 알려진 함정).

- 지금 데이터셋은 `train.cfg.dataset` 문자열 하나고 MNIST만 있다. Dataset 노드가 없다.
- 지금 드롭은 `.json`만 보고 그래프로 연다 (`panels.tsx`의 `onFileDrop`). 데이터 경로는
  거기서 갈라지면 된다.

---

## 그 뒤

10. 데이터 드래그 앤 드롭 (UI는 경로만, 타입 추론은 sidecar). 11번이 경로를 주므로 이제 된다.
12. UE5 / Unity 브릿지. 같은 WS 서버(`server.py`)에 붙는다 — 포트 하나로 끝낸다.

`CLAUDE.md`는 gitignore돼 있다(`.gitignore:2`). 이 문서는 커밋된다.
