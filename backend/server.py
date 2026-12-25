"""sidecar. HTTP/WS 글루만 있고 학습은 runs.py가 한다.

    uv run python server.py                         (아래 __main__)
    uv run uvicorn server:app --reload --port 8765  (고치면서 띄워둘 때)
    uv run python server.py --die-with-parent       (Tauri 셸이 띄울 때)

엔진 브릿지(빌드 순서 12번)도 같은 포트에 붙는다. 127.0.0.1 하나로 끝낸다.

WS는 구독 전용이다. 런을 시작/중단하는 건 HTTP고, 그래서 런이 특정 연결에
묶이지 않는다. 브라우저를 껐다 켜도 서버는 학습을 계속 돌리고 있다.
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import ai
import external
import history
import hub
import runs
from compile import GraphError, build_training, compile_graph
from schema import Graph
from train import Event

# 프론트(`frontend/src/run/runStore.ts`)가 이 포트를 박아 쓴다. 엔진 브릿지(12번)도 같은 포트다.
# 바꾸려면 양쪽을 같이 고쳐야 한다.
HOST, PORT = "127.0.0.1", 8765

_subs: set[asyncio.Queue[Event]] = set()
_loop: asyncio.AbstractEventLoop | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _loop
    _loop = asyncio.get_running_loop()
    yield


app = FastAPI(title="moru sidecar", lifespan=lifespan)
# vite dev 서버(:5173)와 포트가 다르다. Tauri 셸이 붙으면 origin이 또 달라진다.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def _emit(ev: Event) -> None:
    """학습 스레드에서 불린다. 큐에 넣기만 하고 바로 돌려준다 — 여기서 늦으면 학습이 늦는다."""
    if _loop is not None:
        _loop.call_soon_threadsafe(_fanout, ev)


def _fanout(ev: Event) -> None:
    for q in _subs:
        q.put_nowait(ev)


class DatasetRequest(BaseModel):
    path: str


@app.post("/datasets/inspect")
def dataset_inspect(req: DatasetRequest):
    from data import inspect_dataset
    try:
        return inspect_dataset(req.path)
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e)) from e


@app.post("/runs")
async def start_run(g: Graph, request: Request) -> dict:
    """학습 시작 전 서버 쪽 최종 검증 (CLAUDE.md 3번)이 여기에 붙어 있다.

    /compile 엔드포인트를 따로 두지 않는다. 편집 중 검증은 캔버스의 shape 추론이
    이미 하고 있어서 왕복이 늘 이유가 없고, 여기서 막으면 반쯤 돌다 죽는 런이 안 생긴다.

    ponytail: 컴파일을 여기서 한 번, 학습 스레드에서 또 한 번 한다. 몇 ms짜리라
    모델을 실행부로 넘겨서 경계를 더럽히는 것보다 두 번 짓는 게 싸다.
    """
    try:
        model, shapes = compile_graph(g)
        await asyncio.to_thread(build_training, g, model, shapes)
    except GraphError as e:
        raise HTTPException(400, str(e)) from e
    try:
        # 받은 JSON 그대로 런에 붙여둔다. pydantic으로 되덤프하면 기본값이 채워져서
        # 캔버스가 편집하지도 않은 그래프를 "런과 다름"으로 본다.
        return runs.start(g, _emit, await request.json()).snapshot()
    except runs.RunBusy as e:
        raise HTTPException(409, f"이미 돌고 있는 런이 있다 ({e}).") from e


@app.post("/runs/{run_id}/stop")
def stop_run(run_id: str) -> dict:
    run = runs.stop(run_id)
    if run is None:
        raise HTTPException(404, f"런 '{run_id}'을 모른다.")
    return run.snapshot()


@app.get("/runs/current")
def current_run() -> dict | None:
    return runs.snapshot()


# ── 버전 히스토리 ──────────────────────────────────────────────────────
# 런 하나 = 버전 하나. 그래프와 가중치는 history.py가 같은 폴더에 쌍으로 들고 있다.


@app.get("/history")
def history_list() -> list[dict]:
    """최신 버전부터. 그래프까지 실려 나간다 — 복원에 두 번째 왕복이 필요 없다."""
    cur = runs.current()
    return history.records(cur.id if cur else None)


@app.delete("/history/{run_id}")
def history_delete(run_id: str) -> dict:
    cur = runs.current()
    if cur is not None and cur.id == run_id and cur.status == "running":
        raise HTTPException(409, "돌고 있는 런은 지울 수 없다. 먼저 중단할 것.")
    try:
        found = history.delete(run_id)
    except ValueError as e:  # '../..' 같은 id. history가 거부한다
        raise HTTPException(400, str(e)) from e
    if not found:
        raise HTTPException(404, f"버전 '{run_id}'을 모른다.")
    return {"deleted": run_id}


# ── 밖에서 학습 중인 모델 ─────────────────────────────────────────────
# 구경만 한다. 시작도 중단도 없다 (external.py).


@app.get("/structure")
def model_structure() -> dict:
    try:
        return external.structure()
    except external.NoStructure as e:
        raise HTTPException(404, str(e)) from e


@app.get("/structure/progress")
def model_progress(after: int = -1) -> dict | None:
    try:
        return external.progress(after)
    except external.NoStructure as e:
        raise HTTPException(404, str(e)) from e


class HubRequest(BaseModel):
    """둘 중 하나. 경로는 안 받는다 — 파일은 화면이 읽어서 내용만 보낸다."""

    name: str | None = None
    config: dict | None = None


@app.post("/structure/hub")
def hub_structure(req: HubRequest) -> dict:
    """허깅페이스 모델의 구조. 가중치는 안 받는다 (hub.py)."""
    try:
        if req.config is not None:
            return hub.structure(req.config, req.name or "")
        name = hub.model_id(req.name or "")
        return hub.structure(hub.fetch_config(name), name)
    except hub.HubBusy as e:
        raise HTTPException(409, str(e)) from e
    except hub.HubError as e:
        raise HTTPException(400, str(e)) from e


# ── AI ────────────────────────────────────────────────────────────────
# 글루만 여기 있다. 프롬프트도 모델 호출도 ai/ 안에 있고, 코어는 ai/를 모른다.


class EditRequest(BaseModel):
    message: str
    graph: Graph
    history: list[dict] = []


@app.post("/ai/edit")
async def ai_edit(req: EditRequest) -> dict:
    """자연어 -> command 후보. **적용하지 않는다** — 고르는 건 사람이다 (CLAUDE.md 9번).

    그래프의 shape과 마지막 학습 결과를 같이 넘긴다. "정확도 올려줘" 같은 진단 요청은
    그래프만 봐선 원인을 알 수 없다.
    """
    try:
        model, shapes = compile_graph(req.graph)
        inferred, broken = {nid: list(s) for nid, s in shapes.items()}, None
    except GraphError as e:
        # 고쳐달라는 요청이 바로 이 상태에서 온다. 막지 말고 오류를 재료로 넘긴다.
        inferred, broken = None, str(e)

    try:
        # 모델 호출은 동기 SDK다. 스레드로 보내지 않으면 응답 기다리는 동안
        # 이벤트 루프가 멈춰서 학습 metric 스트림이 끊긴다.
        reply = await asyncio.to_thread(
            ai.propose, req.message, req.graph, req.history, inferred, broken, runs.snapshot()
        )
    except ai.AiUnavailable as e:
        raise HTTPException(503, str(e)) from e
    return reply.model_dump()


async def _pump(sock: WebSocket, q: asyncio.Queue[Event]) -> None:
    try:
        while True:
            await sock.send_json(await q.get())
    except Exception:  # 끊긴 소켓. 아래 receive_text가 같이 깨어난다
        pass


@app.websocket("/ws")
async def subscribe(sock: WebSocket) -> None:
    await sock.accept()
    q: asyncio.Queue[Event] = asyncio.Queue()
    # 재연결: 현재 상태 스냅샷 한 번. 놓친 구간은 다시 보내지 않는다.
    q.put_nowait({"type": "snapshot", "run": runs.snapshot()})
    # ponytail: 큐 무제한. 느린 구독자가 메모리를 먹지만 상대는 localhost다.
    _subs.add(q)
    pump = asyncio.create_task(_pump(sock, q))
    try:
        # 클라이언트는 아무것도 안 보낸다. 끊김을 잡으려고 기다릴 뿐이다.
        await sock.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        _subs.discard(q)
        pump.cancel()


def die_with_parent() -> None:
    """부모(Tauri 셸)가 죽으면 따라 죽는다. **단, 학습 중이면 끝날 때까지 기다린다.**

    Windows에서 자식 프로세스는 부모가 죽어도 안 죽고, `uv run`이 중간에 끼어 있어서
    uv를 죽여도 python이 고아로 남는다. 부모가 쥐고 있던 stdin 파이프가 닫히는 걸
    EOF로 보고 나간다 — Job Object(윈도우 전용 unsafe)보다 싸다.

    바로 안 죽는 이유: 런은 서버가 소유한다. 앱을 닫았다 와도 학습은 살아 있어야 한다
    (CLAUDE.md 11번). 셸은 다시 뜰 때 이 sidecar를 찔러보고 살아 있으면 그대로 쓴다.
    """

    def watch() -> None:
        if sys.stdin is None:
            return  # stdin이 없으면 감시할 파이프도 없다
        sys.stdin.read()  # 부모가 살아 있는 동안 블록. 닫히면 EOF로 돌아온다.
        while (run := runs.current()) is not None and run.status == "running":
            # ponytail: 5초 폴링. 학습이 끝나는 순간을 정확히 알 이유가 없다.
            time.sleep(5)
        # uvicorn 종료 훅을 기다리지 않는다. 남은 건 daemon 스레드뿐이다.
        os._exit(0)

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


if __name__ == "__main__":
    import uvicorn

    # 셸이 띄웠으면 셸과 수명을 (대체로) 같이 한다. 손으로 띄웠으면 안 건드린다.
    if "--die-with-parent" in sys.argv:
        die_with_parent()
    # 이게 없으면 `python server.py`가 전부 정의만 하고 조용히 끝난다.
    uvicorn.run(app, host=HOST, port=PORT)
