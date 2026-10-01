"""런 = 서버가 소유하는 객체. WS 연결이나 HTTP 요청과 수명이 따로 논다.

새로고침하거나 앱을 닫았다 와도 학습은 계속 돈다. WS는 구독 채널일 뿐이고,
다시 붙으면 `snapshot()`을 한 번 받는다 — 놓친 구간은 다시 보내지 않는다.

`Run`은 스레드도 torch도 WS도 모른다. 이벤트를 받아 상태만 갱신한다.
실행부는 파일 맨 아래 `_EXECUTOR` 하나다. 나중에 원격 워커로 갈아끼울 자리.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import history
from schema import Graph
from train import Emit, Event, train

Status = str  # "running" | "done" | "stopped" | "error"


class RunBusy(Exception):
    """이미 돌고 있는 런이 있다. ponytail: 동시 런 1개만. 큐는 워커가 생길 때."""


@dataclass
class Run:
    id: str
    status: Status = "running"
    #  캔버스가 보낸 JSON 그대로. pydantic으로 다시 덤프하면 기본값이 채워져서
    #  편집을 안 했는데도 캔버스가 "런과 다름"으로 본다. 9번(체크포인트 페어링)도 이걸 쓴다.
    graph: dict | None = None
    error: str | None = None
    #  train의 start 이벤트 (device, epochs, steps_per_epoch, params, shapes)
    info: Event = field(default_factory=dict)
    #  마지막 metric만 들고 있는다. 전체 이력은 서버가 보관하지 않는다 —
    #  차트는 붙어 있는 클라이언트가 그리고, 새로 붙은 쪽은 여기서부터 그린다.
    last: Event | None = None
    stop_requested: bool = False

    def apply(self, ev: Event) -> None:
        match ev["type"]:
            case "start":
                self.info = ev
            case "metric":
                self.last = ev
            case "status":
                self.status = ev["status"]
                self.error = ev.get("error")

    def snapshot(self) -> dict:
        return {
            "id": self.id,
            "status": self.status,
            "error": self.error,
            "info": self.info,
            "last": self.last,
            "graph": self.graph,
        }


_current: Run | None = None


def current() -> Run | None:
    return _current


def snapshot() -> dict | None:
    return _current.snapshot() if _current else None


def start(g: Graph, emit: Emit, graph_json: dict | None = None) -> Run:
    """런을 만들고 실행부에 넘긴다. 이미 돌고 있으면 거부."""
    global _current
    if _current is not None and _current.status == "running":
        raise RunBusy(_current.id)

    run = Run(id=uuid4().hex[:8], graph=graph_json)
    _current = run
    #  버전이 먼저 생긴다. 가중치는 실행부가 같은 폴더에 쌓는다 — 쌍이 어긋날 자리가 없다.
    history.save(run.snapshot())

    def on_event(ev: Event) -> None:
        ev = {**ev, "run_id": run.id}
        run.apply(ev)
        #  status가 바뀔 때만 디스크에 다시 쓴다. metric마다 쓰면 초당 수십 번이다.
        if ev["type"] == "status":
            history.save(run.snapshot())
        emit(ev)

    _EXECUTOR(run, g, on_event)
    return run


def stop(run_id: str) -> Run | None:
    """중단 요청만 걸어둔다. 실제로 멈추는 건 실행부가 스텝 경계에서 본 다음."""
    if _current is None or _current.id != run_id:
        return None
    _current.stop_requested = True
    return _current


# ── 실행부 경계 ───────────────────────────────────────────────────────
# 원격 워커를 붙일 때 갈아끼우는 건 아래 `_EXECUTOR` 한 줄이다.
# 시그니처 (run, graph, on_event) 만 지키면 Run도 server.py도 안 건드린다.
# 워커 등록/큐/하트비트는 그때 만든다. 지금은 경계만 있으면 된다.


def _local_thread(run: Run, g: Graph, on_event: Emit) -> None:
    def body() -> None:
        try:
            #  가중치를 어디에 쌓는지는 실행부가 안다. 원격 워커면 자기 디스크에 쓰고 올린다.
            train(g, on_event, should_stop=lambda: run.stop_requested,
                  ckpt=history.ckpt_path(run.id))
        except Exception as e:  # 그래프 오류든 CUDA OOM이든 런의 결과로 남긴다
            on_event({"type": "status", "status": "error", "error": f"{type(e).__name__}: {e}"})
        else:
            on_event({"type": "status", "status": "stopped" if run.stop_requested else "done"})

    threading.Thread(target=body, name=f"run-{run.id}", daemon=True).start()


_EXECUTOR = _local_thread


if __name__ == "__main__":
    # 실행부를 가짜로 갈아끼워서 상태 기계만 돌려본다.
    # 이게 되면 경계가 진짜라는 뜻이다 — 런은 스레드도 torch도 모른다.
    import copy
    import shutil
    import tempfile

    history.ROOT = Path(tempfile.mkdtemp())  # 실제 checkpoints/를 더럽히지 않는다

    events: list[Event] = []
    fake_graph = None  # 가짜 실행부는 그래프를 안 본다

    def fake(run: Run, g, on_event: Emit) -> None:
        on_event({"type": "start", "device": "cpu", "epochs": 1, "steps_per_epoch": 2})
        on_event({"type": "metric", "step": 1, "epoch": 1, "loss": 2.3})

    _EXECUTOR = fake
    r = start(fake_graph, events.append, {"nodes": [], "edges": []})
    assert r.status == "running"
    assert snapshot()["graph"] == {"nodes": [], "edges": []}, "런은 자기가 돌고 있는 그래프를 안다"
    assert r.info["device"] == "cpu"
    assert r.last["loss"] == 2.3
    assert [e["type"] for e in events] == ["start", "metric"]
    assert all(e["run_id"] == r.id for e in events), "이벤트에 run_id가 붙어야 한다"

    # 돌고 있으면 두 번째 런은 거부된다
    try:
        start(fake_graph, events.append)
        raise AssertionError("동시 런이 통과했다")
    except RunBusy:
        pass

    # 중단 요청 -> 실행부가 status를 돌려주면 그때 상태가 바뀐다
    assert stop("없는-id") is None
    assert stop(r.id) is r
    assert r.stop_requested and r.status == "running", "요청만으로 멈춘 척하면 안 된다"
    r.apply({"type": "status", "status": "stopped"})
    assert r.status == "stopped"

    # 끝난 런은 스냅샷으로 남고, 다음 런은 통과한다
    snap = copy.deepcopy(snapshot())
    assert snap["status"] == "stopped" and snap["last"]["loss"] == 2.3
    r2 = start(fake_graph, events.append)
    assert r2.id != r.id and snapshot()["id"] == r2.id

    r2.apply({"type": "status", "status": "error", "error": "boom"})
    assert snapshot()["error"] == "boom"

    # 런이 디스크에도 남는다 — 서버를 재시작해도 버전 목록이 살아 있다 (9번)
    byid = {h["id"]: h for h in history.records(current_id=r2.id)}
    assert set(byid) == {r.id, r2.id}, f"두 런이 다 남아야 한다: {list(byid)}"
    # 결과가 디스크에 반영되는 건 status 이벤트가 on_event를 탈 때다. 위에서는 apply를
    # 직접 불러 그 경로를 건너뛰었으므로, 현재 런이 아닌 r은 유령으로 보고된다.
    assert byid[r.id]["status"] == "interrupted"

    # on_event를 타면 결과와 그래프가 쌍으로 남는다
    def finishing(run: Run, g, on_event: Emit) -> None:
        on_event({"type": "start", "device": "cpu", "epochs": 1, "steps_per_epoch": 1})
        on_event({"type": "metric", "step": 1, "epoch": 1, "loss": 0.5})
        on_event({"type": "status", "status": "done"})

    _EXECUTOR = finishing
    r3 = start(fake_graph, events.append, {"nodes": [{"id": "x"}], "edges": []})
    rec = history.records()[0]
    assert rec["id"] == r3.id and rec["status"] == "done", f"끝난 런이 디스크에 남아야 한다: {rec}"
    assert rec["last"]["loss"] == 0.5 and rec["graph"] == {"nodes": [{"id": "x"}], "edges": []},         "그래프와 결과가 한 레코드에 쌍으로 있어야 한다"
    assert history.ckpt_path(r3.id).parent == history.ROOT / r3.id, "가중치도 같은 폴더다"
    shutil.rmtree(history.ROOT)

    print("runs.py self-check OK")
