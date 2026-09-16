# 현재 상태

빌드 순서 **1~7번 완료**, 다음은 **8번 (채팅 패널 → AI 편집)**.

```bash
cd frontend && npm run build && npm run check && npm run lint
cd backend  && uv run python compile.py          # 자체 점검 + shape 대조표
cd backend  && uv run python runs.py             # 런 상태 기계 자체 점검
cd backend  && uv run python train.py ../examples/mnist_cnn.graph.json --check
```

전부 초록인 상태에서 시작할 것.

앱을 띄우려면 sidecar와 프론트를 각각 올린다 (Tauri 셸은 아직 없다 — 11번):

```bash
cd backend  && uv run uvicorn server:app --port 8765
cd frontend && npm run dev
```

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

노드 6종: input, conv2d, relu, maxpool2d, flatten, linear.
`examples/mnist_mlp.graph.json`, `mnist_cnn.graph.json` 둘 다 UI에서 열리고 학습도 된다.

### 6번은 축소판이다

dockview/react-mosaic 없이 그냥 flex 3단(라이브러리 · 캔버스 · Inspector)이다.
패널을 떼어내거나 재배치할 수 없다. 7번의 차트 패널은 캔버스 아래 고정 높이로 붙였고
아직 버틴다. 8번 채팅 패널까지 고정 배치로 되면 dockview는 계속 미룬다.
창을 나누고 싶어지는 순간 도입.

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

---

## 깨면 안 되는 것

새 세션이 무심코 되돌리기 쉬운 것들. 전부 이유가 있어서 그렇게 돼 있다.

- **그래프 편집은 `applyCommand`만 거친다.** 스토어 직접 수정 금지. AI 편집(8번)이 같은 길을 타야 한다.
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
- command 레이어는 shape을 거부하지 않는다. 트랜잭션 중간 상태가 일시적으로 안 맞을 수 있어서.
  대신 노드가 빨갛게 된다. **AI 편집(8번)이 붙으면 이 판단을 다시 볼 것.**
- 자동 배치는 깊이×세로 한 칸짜리다. Inception 브랜치가 굵어지면 겹친다 → dagre.
- 저장은 브라우저 다운로드다. Tauri 셸이 붙으면 파일 다이얼로그로 교체.
- 다입력 노드(Add/Concat)가 없다. 노드당 입력 1개를 스키마·컴파일러·command가 모두 가정한다.
  GoogLeNet/ResNet을 하려면 여기부터 손대야 한다 (빌드 순서와 별건).
- **체크포인트가 없다.** 학습이 끝나도 가중치가 안 남는다. 9번에서 그래프 버전과 쌍으로.
- **노드 위 gradient norm / loss 오버레이 없음.** `BaseNode`가 이미 `data.shape`/`data.error`를
  받아 그리므로 같은 자리에 얹으면 된다. metric은 `run/runStore.ts`의 `series`에 이미 흐른다.
- 차트는 loss와 epoch 끝 accuracy 두 줄뿐이다. 축 두 개(왼쪽 loss, 오른쪽 acc) 고정.
- WS 구독자 큐가 무제한이다. 느린 구독자가 메모리를 먹는다 — 상대가 localhost라 놔뒀다.

---

## 다음: 8번 — 채팅 패널 → AI 편집

### 순서

1. **AI 레이어를 처음부터 별도 모듈로.** `backend/ai/` (또는 `frontend/src/ai/`) 밖으로
   새지 않게 한다. 나중에 오픈코어로 떼어낼 여지 (CLAUDE.md 10번).
2. **AI는 command JSON을 뱉는다.** PyTorch 코드도, 그래프 전체도 아니다.
   `frontend/src/graph/commands.ts`의 `Command` 유니온이 그대로 출력 스키마다 —
   사람의 GUI 조작과 AI 편집이 같은 `applyCommand`를 타야 검증·undo가 공짜로 따라온다.
3. **여러 command는 `apply(...cmds)` 한 번으로.** Ctrl+Z 한 번에 통째로 되돌아간다.
   `loadGraph`가 이미 그렇게 쓴다.
4. API 모델(anthropic/openai) 먼저. 로컬(ollama)은 그 다음 —
   structured output으로 JSON 스키마를 강제하지 않으면 계속 깨진다.
5. 채팅 상태는 `sessionStore`. **zundo 걸지 않는다** (대화가 Ctrl+Z에 되감긴다).

### 주의

- **command 레이어는 shape을 거부하지 않는다.** 지금은 노드가 빨개질 뿐이다.
  AI가 이상한 편집을 하면 그대로 들어간다는 뜻이라, 8번에서 이 판단을 다시 봐야 한다.
- **진단 요청은 그래프만으론 못 푼다** (CLAUDE.md 9번). "화질 깔끔하게" 같은 요청엔
  loss 곡선·메트릭·**출력 샘플 이미지**를 같이 넘긴다. 체커보드, 뿌연 출력, 정규화 불일치,
  학습 부족이 그래프상으로는 전부 똑같이 생겼다. 샘플 이미지는 아직 sidecar가 안 만든다.
- 애매한 요청은 바로 적용하지 말고 **후보 2~3개를 제안**해서 사람이 고르게 한다.
- **GPU 경합**: 학습 중 로컬 LLM을 부르면 OOM이거나 학습이 기어간다.
  `runStore`의 `run.status === "running"`을 보고 API 모델로 넘기거나 LLM을 언로드한다.

---

## 그 뒤

9. 버전 히스토리 (그래프 스냅샷 + 체크포인트 페어링).
   런이 이미 `Run.graph`로 자기 그래프를 들고 있으니, 여기에 가중치를 쌍으로 붙이면 된다.
10. 데이터 드래그 앤 드롭 (UI는 경로만, 타입 추론은 sidecar)
11. **Tauri 셸** — sidecar 프로세스 관리, 파일 다이얼로그(저장이 브라우저 다운로드를 벗어난다),
    OS 키체인(API 키). 지금은 uvicorn과 vite를 손으로 두 개 띄운다.
12. UE5 / Unity 브릿지. 같은 WS 서버(`server.py`)에 붙는다 — 포트 하나로 끝낸다.

`CLAUDE.md`는 gitignore돼 있다(`.gitignore:2`). 이 문서는 커밋된다.
