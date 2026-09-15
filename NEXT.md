# 현재 상태

빌드 순서 **1~8번 완료**, 다음은 **9번 (버전 히스토리)**.

```bash
cd frontend && npm run build && npm run check && npm run lint
cd backend  && uv run python compile.py          # 자체 점검 + shape 대조표
cd backend  && uv run python runs.py             # 런 상태 기계 자체 점검
cd backend  && uv run python -m ai.edit          # 프롬프트 조립 (API 안 부름)
cd backend  && uv run python train.py ../examples/mnist_cnn.graph.json --check
```

전부 초록인 상태에서 시작할 것.

앱을 띄우려면 sidecar와 프론트를 각각 올린다 (Tauri 셸은 아직 없다 — 11번).
AI 편집을 쓰려면 `backend/.env.example`을 `.env`로 복사하고 키를 채운다 —
**키가 없어도 캔버스·컴파일러·학습은 전부 돈다.**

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
| 8 | 채팅 패널 → AI 편집 | `backend/ai/`, `frontend/src/ai/` |

노드 6종: input, conv2d, relu, maxpool2d, flatten, linear.
`examples/mnist_mlp.graph.json`, `mnist_cnn.graph.json` 둘 다 UI에서 열리고 학습도 된다.

### 6번은 축소판이다

dockview/react-mosaic 없이 그냥 flex 3단(라이브러리 · 캔버스 · Inspector)이다.
패널을 떼어내거나 재배치할 수 없다. 차트(7번)는 캔버스 아래, 채팅(8번)은 오른쪽 끝에
고정 폭으로 붙였고 아직 버틴다. 이제 가로로 네 칸이라 1440px에서 캔버스가 ~690px다.
여기서 더 좁아져서 불편해지는 순간이 dockview 도입 시점이다.

### 7번은 이렇게 생겼다

**런은 서버가 소유하는 객체다.** WS는 구독 채널일 뿐이라 새로고침하거나 앱을 닫았다 와도
학습이 계속 돈다. 시작/중단은 HTTP(`POST /runs`, `POST /runs/{id}/stop`)라서
런이 특정 연결에 묶이지 않는다.

- 동시 런 **1개**만 허용. 돌고 있으면 409.
- **재연결하면 스냅샷 한 번**(`{type:"snapshot"}`)이 전부다. 놓친 구간은 다시 안 보낸다 —
  차트는 그 마지막 한 점에서 이어 그린다. 서버는 metric 이력을 보관하지 않는다.
- 끝난 런은 메모리에만 남는다. 서버를 재시작하면 사라진다.
- `POST /compile`은 학습 전 최종 검증이다. 프론트가 `학습` 누를 때 먼저 부르므로
  반쯤 돌다 죽는 런이 안 생긴다.

파일 배치:

| 어디 | 뭘 아는가 |
|---|---|
| `backend/train.py` | 학습 루프 하나. CLI와 서버가 같은 `train(g, on_event, should_stop)`을 쓴다 |
| `backend/runs.py` | 런 객체 + 실행부 경계. FastAPI도 WS도 모른다 |
| `backend/server.py` | HTTP/WS 글루. torch를 모른다 |
| `frontend/src/run/runStore.ts` | 구독 + 런 상태. **zundo 없음** |
| `frontend/src/run/LossChart.tsx` | uPlot. React 렌더 사이클 밖 |

### 8번은 이렇게 생겼다

**AI는 PyTorch 코드가 아니라 command JSON을 뱉는다.** 그리고 그 command는 사람이
GUI로 편집할 때와 **완전히 같은** `applyCommand`를 탄다. 검증·undo·히스토리가 공짜로 붙는다.

- `Command` 유니온이 이제 **`backend/schema.py`에서 생성된다** (`GenTypes["command"]`).
  같은 pydantic 모델이 structured output 스키마가 되므로 **모르는 op나 모르는 노드 타입은
  애초에 생성되지 않는다.** 남는 위험(없는 id를 가리키는 connect 등)은 `CommandError`가 잡고,
  immer가 트랜잭션을 통째로 버린다 — 반쯤 적용된 그래프가 안 생긴다.
- AI 편집 한 번 = **Ctrl+Z 한 칸**. `run(...commands)` 한 번에 다 넣는다.
- 새 노드 좌표는 `apply`가 끝에 `autoLayout`을 돌려서 준다. AI는 `ui`를 안 보낸다.
- shape은 서버가 다시 추론하지 않는다. **캔버스가 화면에 그리고 있는 값을 그대로 넘긴다** —
  AI를 부르는 순간은 대개 그래프가 깨져 있을 때라 `compile_graph`는 첫 오류에서 던져 못 쓴다.
- 런 상태는 프론트가 안 보낸다. `runs.snapshot()`을 서버가 직접 읽어 프롬프트에 붙인다.
  "loss가 안 떨어져" 같은 진단 요청이 이걸 근거로 답한다.

| 어디 | 뭘 아는가 |
|---|---|
| `backend/schema.py` | `Command` 모델. 편집 어휘의 단일 진실 공급원 |
| `backend/ai/edit.py` | 프롬프트 조립 + Claude 호출. `build_context`는 네트워크를 안 탄다 |
| `backend/ai/router.py` | `POST /ai/edit`. `server.py`는 `include_router` 한 줄만 안다 |
| `frontend/src/ai/sessionStore.ts` | 대화 + 전송. **zundo 없음** |
| `frontend/src/sidecar.ts` | 포트와 POST 헬퍼. 여기 하나만 포트를 안다 |

`backend/ai/`를 통째로 지우고 `server.py`의 두 줄만 빼면 나머지는 그대로 돈다
(CLAUDE.md 10번 — 오픈코어 전환 여지).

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
- **`Command`를 손으로 고치지 않는다.** `commands.ts`의 `Command`는 `GenTypes["command"]`
  파생이다. op를 추가하려면 `schema.py`에 넣고 `npm run gen:types` — 그러면 `applyCommand`의
  switch가 exhaustiveness에서 컴파일 에러를 내며 처리할 곳을 알려준다.
- **AI 편집은 `run(...commands)` 한 번으로 넣는다.** 나눠 부르면 Ctrl+Z가 여러 칸이 되고,
  AI 편집의 유일한 안전망이 그 한 칸이다.
- **`apply`의 `autoLayout` 한 줄을 빼지 마라.** AI는 `ui`를 안 보내므로 빼면 새 노드가
  전부 (0,0)에 겹친다. `autoLayout`은 `ui`가 있는 노드를 건드리지 않는다.
- **AI 레이어는 `ai/` 밖으로 새지 않게 한다.** 코어가 `ai`를 import하는 곳은
  `server.py`의 `include_router` 한 줄뿐이다.

---

## 미검증 / 알려진 구멍

- **핀 드래그로 엣지 잇기 — 미검증.** 브라우저 자동화의 합성 드래그가 React Flow의 d3-drag를
  건드리지 못해 확인을 못 했다. 로직(`connectionError`, connect command)은 검사로 덮여 있지만
  제스처 자체는 사람이 한 번 해봐야 한다. **아직 안 했다. 8번 시작 전에 손으로 확인할 것.**
- **두 번째 파일 로드 시 fitView — 미검증.** 네이티브 파일 선택창을 자동화로 못 열었다.
  툴바가 로드 후 `useReactFlow().fitView()`를 직접 부르는 구조라 되어야 맞다.
- 파라미터 값 검증이 클라이언트에 없다 (zod 미설치). spec의 `min`만 본다. 최종 검증은 pydantic.
- command 레이어는 shape을 거부하지 않는다. 트랜잭션 중간 상태가 일시적으로 안 맞을 수 있어서.
  대신 노드가 빨갛게 된다. **AI 편집(8번)이 붙으면 이 판단을 다시 볼 것.**
- 자동 배치는 깊이×세로 한 칸짜리다. Inception 브랜치가 굵어지면 겹친다 → dagre.
- 저장은 브라우저 다운로드다. Tauri 셸이 붙으면 파일 다이얼로그로 교체.
- 다입력 노드(Add/Concat)가 없다. 노드당 입력 1개를 스키마·컴파일러·command가 모두 가정한다.
  GoogLeNet/ResNet을 하려면 여기부터 손대야 한다 (빌드 순서와 별건).
- **학습 중 그래프 편집을 막지 않는다.** 캔버스를 고쳐도 돌고 있는 런은 시작할 때 받은
  그래프로 계속 간다. 지금은 "보고 있는 그래프 ≠ 돌고 있는 그래프"가 화면에 안 드러난다.
  9번(버전 히스토리)에서 런에 그래프 스냅샷을 붙이면 자연스럽게 풀린다.
- **체크포인트가 없다.** 학습이 끝나도 가중치가 안 남는다. 9번에서 그래프 버전과 쌍으로.
- **노드 위 gradient norm / loss 오버레이 없음.** `BaseNode`가 이미 `data.shape`/`data.error`를
  받아 그리므로 같은 자리에 얹으면 된다. metric은 `run/runStore.ts`의 `series`에 이미 흐른다.
- 차트는 loss와 epoch 끝 accuracy 두 줄뿐이다. 축 두 개(왼쪽 loss, 오른쪽 acc) 고정.
- WS 구독자 큐가 무제한이다. 느린 구독자가 메모리를 먹는다 — 상대가 localhost라 놔뒀다.
- **AI 편집의 실제 모델 호출은 아직 사람 손으로 확인 안 됐다.** 프론트→라우터→키 검사까지는
  브라우저로 확인했고, 적용/롤백/Ctrl+Z는 가짜 응답으로 확인했다. `messages.parse`가
  실제로 우리 스키마를 받아주는지는 키를 넣고 한 번 눌러봐야 안다.
- **후보 2~3개 제안이 없다** (CLAUDE.md 9번). 지금은 바로 적용하고 Ctrl+Z로 되돌린다.
  애매한 요청은 프롬프트가 "되물어라"로 막고 있을 뿐이다.
- **진단에 출력 샘플 이미지가 없다.** loss 곡선과 메트릭만 넘긴다. 체커보드·뿌연 출력·
  정규화 불일치가 그래프상으로는 전부 똑같이 생기므로, 이미지 없이는 여기까지가 한계다.
- AI 응답이 스트리밍이 아니다. 긴 답에서 답답할 수 있다.
- 대화는 메모리에만 있다. 새로고침하면 사라진다 (그래프는 안 사라진다).
- `_client()`가 `ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN`만 본다. OAuth 프로필 같은
  다른 자격증명을 쓰면 키가 없다고 거부당한다 — CLAUDE.md가 `.env`를 규칙으로 정해서 그렇다.

---

## 다음: 9번 — 버전 히스토리 (그래프 스냅샷 + 체크포인트 페어링)

### 왜 지금인가

8번이 붙으면서 **AI가 그래프를 바꾸기 시작했다.** 되돌리는 수단이 Ctrl+Z 하나뿐인데
zundo는 메모리에만 살고 앱을 닫으면 사라진다. "AI가 세 번 고치기 전 상태가 더 좋았다"를
지금은 복구할 수 없다.

### 순서

1. **런에 그래프 스냅샷을 붙인다.** `runs.Run`에 시작할 때 받은 `Graph`를 그대로 보관.
   이러면 "보고 있는 그래프 ≠ 돌고 있는 그래프" 문제(아래 구멍 항목)도 같이 풀린다.
2. **체크포인트를 그래프 버전과 쌍으로 저장한다.** 따로 저장하면 롤백해도 가중치가
   안 맞아 무의미하다 (CLAUDE.md 알려진 함정).
3. 가중치는 **절대 커밋하지 않는다.** 그래프 JSON만 커밋된다 (저장소 규칙).
4. UI는 목록에서 고르면 그래프가 그 버전으로 돌아가는 정도로 시작.

### 주의

- 스냅샷을 `graphStore`에 넣지 마라. zundo가 히스토리에 통째로 복사하기 시작한다.
- AI 편집 한 번 = undo 한 칸이라는 성질을 깨지 마라. 8번이 그걸로 안전망을 삼고 있다.

---

## 그 뒤

10. 데이터 드래그 앤 드롭 (UI는 경로만, 타입 추론은 sidecar)
11. **Tauri 셸** — sidecar 프로세스 관리, 파일 다이얼로그(저장이 브라우저 다운로드를 벗어난다),
    OS 키체인(지금 API 키가 `backend/.env`에 평문으로 있다). 지금은 uvicorn과 vite를 손으로 둘 띄운다.
12. UE5 / Unity 브릿지. 같은 WS 서버(`server.py`)에 붙는다 — 포트 하나로 끝낸다.

`CLAUDE.md`는 gitignore돼 있다(`.gitignore:2`). 이 문서는 커밋된다.
