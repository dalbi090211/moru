"""sidecar. HTTP/WS 글루만 있고 학습은 runs.py가 한다.

    uv run uvicorn server:app --port 8765

엔진 브릿지(빌드 순서 12번)도 같은 포트에 붙는다. 127.0.0.1 하나로 끝낸다.

WS는 구독 전용이다. 런을 시작/중단하는 건 HTTP고, 그래서 런이 특정 연결에
묶이지 않는다. 브라우저를 껐다 켜도 서버는 학습을 계속 돌리고 있다.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

import runs
from ai.router import router as ai_router
from compile import GraphError, build_training, compile_graph
from schema import Graph
from train import Event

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

# AI 레이어는 여기 한 줄로만 붙는다. ai/를 지우면 이 줄과 위 import만 지우면 된다.
app.include_router(ai_router)


def _emit(ev: Event) -> None:
    """학습 스레드에서 불린다. 큐에 넣기만 하고 바로 돌려준다 — 여기서 늦으면 학습이 늦는다."""
    if _loop is not None:
        _loop.call_soon_threadsafe(_fanout, ev)


def _fanout(ev: Event) -> None:
    for q in _subs:
        q.put_nowait(ev)


@app.post("/compile")
def compile_only(g: Graph) -> dict:
    """학습 시작 전 최종 검증 (CLAUDE.md 3번의 서버 쪽). 캔버스의 shape 추론과 대조한다."""
    try:
        model, shapes = compile_graph(g)
        build_training(g, model, shapes)
    except GraphError as e:
        raise HTTPException(400, str(e)) from e
    return {
        "shapes": {nid: list(s) for nid, s in shapes.items()},
        "params": sum(p.numel() for p in model.parameters()),
    }


@app.post("/runs")
def start_run(g: Graph) -> dict:
    try:
        return runs.start(g, _emit).snapshot()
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
