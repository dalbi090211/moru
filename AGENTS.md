# Moru

신경망을 노드로 조립하고 학습시키는 비주얼 에디터. AI가 그래프 구조 편집을 도와준다.

언리얼 블루프린트가 게임 로직에 한 것을 신경망 설계에 하는 것이 목표다.
사용자는 캔버스에서 노드를 잇고, 핀 타입(텐서 shape)이 안 맞으면 연결이 거부되며,
학습을 실행하면 loss가 노드 위로 흐른다. 그 위에 AI가 얹혀서
"여기 conv 2개 넣어줘", "출력 해상도 낮춰줘" 같은 자연어 지시로 그래프를 편집한다.

## 왜 만드는가

노드 에디터 + 학습 부분은 이미 성숙한 영역이다 (Sony Neural Network Console, TensorBloom 등).
LLM으로 아키텍처를 편집하는 연구(LLM-guided NAS)도 활발하다.
**하지만 둘의 교집합 — 캔버스 위에서 대화로 구조를 고치는 도구 — 는 아직 없다.**
그게 이 프로젝트의 유일한 차별점이고, 여기에 시간을 쓴다.

두 번째 차별점은 **언리얼/유니티 브릿지**다. 게임 개발자는 PyTorch를 모르고
ML 엔지니어는 UE를 모른다. 그 사이를 메우는 도구는 경쟁자가 없다.

## 프로젝트 성격

- 개인 취미 프로젝트. 본업은 UE5 C++ 게임 개발이다.
- 시간 제약이 있으므로 **핵심에만 직접 시간을 쓴다.**
  - 직접 작성: 그래프 스키마, shape 추론, command 시스템, PyTorch 컴파일러
  - AI에게 위임: React 컴포넌트, 패널 레이아웃, FastAPI 보일러플레이트, 빌드 스크립트
- TypeScript는 익숙하지 않다. TS 코드를 제안할 때는 C++ 대응 개념을 곁들여 설명할 것.
- Python/PyTorch 쪽은 GoogLeNet 수준까지 학습했다. residual, transformer는 개념만 안다.

---

## 아키텍처

```
[Tauri 셸 (Rust)]
      │  프로세스 관리 / OS 키체인 / 파일 다이얼로그
      ├── [WebView: TypeScript + React]   노드 에디터, 채팅 창, 히스토리
      └── [Python sidecar: FastAPI + PyTorch]   컴파일, 학습
              ↑ WebSocket (127.0.0.1)
        [UE5 / Unity 플러그인]
```

3프로세스 구조. PyTorch가 Python이라 Tauri 안에서 직접 못 돌리므로 sidecar로 분리한다.
엔진 브릿지도 같은 WS 서버에 붙어서 포트 하나로 끝낸다.

### 기술 스택

**프론트엔드 (TypeScript)**

| 라이브러리 | 용도 |
|---|---|
| `@xyflow/react` | 노드 에디터. 대안 없음 |
| `zustand` + `immer` | 상태 |
| `zundo` | undo/redo (zustand 미들웨어) |
| `uplot` | loss 곡선. 실시간엔 Recharts보다 훨씬 빠름 |
| `zod` | 그래프 JSON 런타임 검증 |
| `dockview` 또는 `react-mosaic` | 패널 레이아웃 |
| `tailwindcss` | 스타일 |

**백엔드 (Python)**

| 라이브러리 | 용도 |
|---|---|
| `fastapi` + `uvicorn` | HTTP + WebSocket |
| `pydantic` v2 | **그래프 스키마의 단일 진실 공급원** |
| `torch`, `torchvision` | 컴파일 타깃 + 데이터셋 |
| `pillow` | 출력 샘플 이미지 인코딩 (AI 진단용) |

**AI 레이어**

| 라이브러리 | 용도 |
|---|---|
| `anthropic` / `openai` | API 모델 |
| `ollama` | 로컬 모델. structured output으로 JSON 스키마 강제 |

**엔진 브릿지**

- UE5: `FWebSocketsModule` (내장)
- Unity: `NativeWebSocket`

---

## 설계 원칙 (반드시 지킬 것)

### 1. 그래프 편집은 예외 없이 command를 거친다

스토어를 직접 수정하는 코드를 만들지 않는다. 모든 편집은 command 객체로 표현한다.

```ts
type Command =
  | { op: 'add_node'; node: GraphNode }
  | { op: 'insert_nodes'; after: NodeId; nodes: GraphNode[] }
  | { op: 'connect'; from: PortRef; to: PortRef }
  | { op: 'set_param'; id: NodeId; key: string; value: unknown }
  | { op: 'delete'; ids: NodeId[] };
```

이유: **사람의 GUI 조작과 AI의 편집이 완전히 같은 경로를 타야 한다.**
그래야 검증·undo·히스토리가 AI 편집에도 자동으로 적용된다.
AI에게는 PyTorch 코드가 아니라 이 command JSON을 뱉게 한다.

AI가 여러 노드를 넣었으면 `transact`로 묶어서 Ctrl+Z 한 번에 되돌아가게 한다.

**command는 이미 원하는 상태면 no-op으로 통과한다. 구조적으로 잘못된 요청만 거부한다.**
AI는 의도를 중복 서술한다 — `insert_nodes`가 이미 이은 엣지를 또 `connect`하는 식이다.
그걸 에러로 치면 멀쩡한 후보가 트랜잭션째로 버려진다. 같은 엣지 재연결과 없는 엣지
끊기는 통과시키고, 사이클·다중입력·없는 노드·없는 파라미터는 그대로 거부한다.

### 2. pydantic이 타입의 진실 공급원

`types.gen.ts`는 pydantic → JSON Schema → TypeScript 자동 생성물이다.
**손으로 편집 금지.** 스키마를 바꿨으면 `npm run gen:types`를 돌린다.
양쪽을 손으로 관리하면 반드시 어긋난다.

### 3. shape 추론은 클라이언트/서버 양쪽에 둔다

- 클라이언트: 즉각 피드백 (핀 색, 엣지 라벨, `isValidConnection`으로 연결 거부)
- 서버: 학습 시작 전 최종 검증

중복 구현이지만 서버 왕복하면 UX가 죽는다. 공식을 바꾸면 **양쪽 다 수정할 것.**

핀 타입 시스템이 이 프로젝트의 블루프린트다움의 90%다.
AI가 이상한 편집을 해도 앱이 거부하므로 AI 신뢰도 문제도 여기서 상당 부분 해결된다.

### 4. 노드는 레지스트리 테이블 하나로 정의한다

노드마다 컴포넌트를 손으로 만들지 않는다.
`NODE_SPECS`에 항목 하나 추가 = 새 노드 추가.
`BaseNode` 컴포넌트가 spec을 읽어 핀과 속성 UI를 자동 생성하고,
Inspector 패널도 같은 spec에서 폼을 만든다.

### 5. autograd를 직접 구현하지 않는다

그래프를 PyTorch `nn.Module`로 컴파일하고 autograd에 맡긴다.
자체 autograd 엔진은 그 자체로 별개 프로젝트다.

### 6. 레이어 분리는 데이터/모델/학습

순전파·역전파·구조 3분할은 실제 프레임워크와 안 맞는다.
**역전파는 순전파에서 자동 유도되므로 편집 대상이 아니라 시각화 대상이다.**
학습 중 gradient norm, loss 흐름을 노드 위에 오버레이한다.

| 레이어 | 노드 |
|---|---|
| 데이터 | Dataset, Transform, Split, DataLoader |
| 모델 | Conv2d, Linear, Activation, Add, Concat, LayerNorm, MatMul, Softmax, Mask |
| 학습 | Loss, Optimizer, Scheduler, Metric, Trainer |

`Add` 노드(residual)는 필수다. 이게 없으면 현대 모델을 아무것도 못 만든다.

### 7. 실시간 metric은 React 상태에 넣지 않는다

학습 metric은 초당 수십 개 온다. zustand에 넣으면 캔버스가 멈춘다.
ref 버퍼에 쌓고 rAF로 uPlot에 직접 주입한다. 차트는 React 렌더 사이클 밖에 둔다.

### 8. 상태 스토어는 4개로 분리

`graphStore`(undo 대상), `sessionStore`(채팅), `runStore`(학습), `uiStore`(레이아웃).
**graphStore만 zundo를 건다.** 채팅이나 loss가 히스토리에 섞이면
Ctrl+Z에 대화가 되감기는 참사가 난다.

`partialize`로 파생값(shapes)을 히스토리에서 제외한다.

**`handleSet`에 debounce는 걸지 않는다.** 드래그 중 히스토리 폭증을 막으려던 건데,
시간 창은 편집의 성격을 구분하지 못한다. 250ms 안에 들어온 별개 편집(수동 편집 직후
AI 편집)까지 한 칸으로 합쳐서 Ctrl+Z 한 번에 둘 다 날아간다.

드래그는 발생 지점에서 막는다. `onNodeDragStop`에서 `move_node`를 한 번만 보내면
프레임당 command가 애초에 스토어까지 오지 않는다. 히스토리를 나중에 뭉치는 것보다
command를 처음부터 안 만드는 쪽이 싸다.

### 9. AI 편집의 두 종류를 구분한다

- **결정적 요청** ("픽셀 수 낮춰줘", "conv 넣어줘") → 그래프 JSON만 넘기면 된다
- **진단 요청** ("화질 깔끔하게") → loss 곡선, 메트릭, **출력 샘플 이미지**를 같이 넘긴다

후자는 그래프만 봐선 원인을 알 수 없다. 체커보드 아티팩트, 뿌연 출력,
정규화 불일치, 학습 부족이 전부 그래프상으로는 동일하게 생겼다.
이미지를 멀티모달 모델에 넣으면 즉시 구분된다.

애매한 요청은 바로 적용하지 말고 **후보 2~3개를 제안**해서 사람이 고르게 한다.

### 10. AI 레이어는 처음부터 별도 모듈로 분리

나중에 오픈코어로 전환할 가능성을 열어둔다. 코어와 뒤섞이면 떼어낼 수 없다.

### 11. 런은 서버가 소유한다. 학습 실행부는 교체 가능한 경계 뒤에 둔다

런 상태를 특정 WS 연결이나 프로세스에 묶지 않는다. 새로고침하거나 앱을 닫았다 와도
학습이 살아 있어야 한다. WS는 구독 채널일 뿐이고 런의 진실은 서버가 들고 있다.

**장기 방향**: 나중에 워커를 여러 대 등록해서 **런 단위로** 분산 실행한다.
같은 학습을 여러 GPU에 쪼개는 게 아니라 — 가정 네트워크로는 통신이 계산보다 비싸서
의미 없다 — 하이퍼파라미터 스윕을 3대에서 동시에 돌리는 식이다. 그래서 학습 실행부에
"로컬 스레드에서 돈다"는 가정을 박지 않는다. 워커 등록·큐·하트비트는 그때 만들고,
지금은 갈아끼울 경계(`backend/runs.py`의 `_EXECUTOR`)만 남긴다.

---

## 알려진 함정

- **GPU 경합**: 학습과 로컬 LLM이 같은 GPU를 쓴다. 학습 중 로컬 LLM 호출하면
  OOM이 나거나 학습이 기어간다. 학습 중엔 API 모델로 넘기거나 LLM을 언로드한다.
- **로컬 LLM JSON 파싱 실패**: Ollama structured output이나 llama.cpp GBNF grammar로
  스키마를 강제하지 않으면 계속 깨진다.
- **버전 히스토리와 체크포인트**: 그래프 버전과 가중치를 **반드시 쌍으로** 저장한다.
  안 그러면 롤백해도 가중치가 안 맞아 무의미하다.
- **노드 폴딩 없으면 캔버스 지옥**: 트랜스포머 12층 쌓는 순간 화면이 죽는다.
  여러 노드를 하나로 접는 기능이 필요하다.
- **드래그 앤 드롭 데이터**: UI는 파일 경로만 받고, sidecar가 타입을 추론한다
  (폴더+이미지 → ImageFolder, csv → tabular). UI가 데이터를 직접 읽으면 대용량에서 죽는다.
- **Python 배포**: PyTorch+CUDA를 번들하면 설치 파일이 3GB를 넘는다.
  첫 실행 시 `uv`로 환경을 자동 구성하는 방식을 쓴다.

---

## 저장소 규칙

- 라이선스 **Apache-2.0**. MIT가 아니다.
  드래그앤드롭 → 프레임워크 독립 IR → 코드 생성 구조에 관한 MS 특허가 존재하므로
  명시적 특허 그랜트 조항이 필요하다.
- **가중치·체크포인트·데이터셋은 절대 커밋하지 않는다.** 바이너리는 diff가 안 돼서
  히스토리에 통째로 쌓이고, 나중에 지워도 영원히 남는다.
- **그래프 JSON은 반드시 커밋한다.** 이게 이 프로젝트의 실제 소스코드다.
  `examples/*.graph.json`은 gitignore 예외로 둔다.
- API 키는 `.env`로 빼고 `.env.example`만 커밋한다.
- `types.gen.ts`는 자동 생성물이지만 커밋한다 (클론하자마자 빌드되도록).

---

## 빌드 순서

핵심은 **1번을 UI 없이 먼저 끝내는 것**이다.
UI부터 만들면 나중에 컴파일러가 요구하는 스키마와 안 맞아서 노드 에디터를 전부 갈아엎게 된다.

1. pydantic 그래프 스키마 → `nn.Module` 컴파일러.
   FastAPI도 UI도 없이 `python train.py graph.json`으로 MNIST가 도는지만 확인
2. `NODE_SPECS` + `BaseNode` + React Flow 캔버스 (노드 3종만)
3. `graphStore` + command 시스템 + zundo
4. shape 추론 + `isValidConnection`
5. Inspector (spec에서 폼 자동 생성)
6. 패널 시스템
7. WS + 학습 metric 스트리밍 + 차트
8. 채팅 패널 → AI 편집 (API 모델로 먼저, 로컬은 나중)
9. 버전 히스토리 (스냅샷 + 체크포인트 페어링)
10. 데이터 드래그 앤 드롭
11. Tauri 셸 — sidecar 프로세스 관리, 파일 다이얼로그, OS 키체인.
    그 전까지는 uvicorn과 vite를 손으로 따로 띄운다
12. UE5 / Unity 브릿지

### 검증용 마일스톤 모델

1. **MNIST MLP** — 컴파일러가 도는지
2. **GoogLeNet Inception 모듈** — 병렬 브랜치 + concat이라 순차 그래프로 표현 불가.
   처음부터 진짜 DAG를 강제하므로 나중에 구조를 갈아엎을 일이 없어진다
3. **ResNet block** — 노드 3개(Conv, Conv, Add). 지난 10년의 핵심
4. **Transformer block** — MatMul, Softmax, Mask, LayerNorm 추가.
   여기까지 되면 노드 폴딩이 필요해진다
