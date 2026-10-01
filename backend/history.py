"""버전 히스토리. 런 하나 = 디렉터리 하나.

    checkpoints/<run_id>/
      run.json   런 스냅샷(그래프가 이 안에 있다) + created
      model.pt   state_dict. 실행부가 쓴다.

**그래프와 가중치가 같은 폴더에 들어가서 쌍이 어긋날 수가 없다** (CLAUDE.md 알려진 함정).
롤백해도 가중치가 안 맞는 사태는 구조적으로 안 생긴다.

torch도 FastAPI도 모른다. `Run.snapshot()` dict만 받는다. 인덱스 파일도 DB도 없다 —
목록은 glob이다. ponytail: 런이 수백 개가 되면 그때 인덱스를 만든다.

끝난 런이 서버 재시작에 사라지던 문제(런은 메모리에만 있었다)도 여기서 닫힌다.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from time import time

#  data/와 같은 높이. .gitignore에 `checkpoints/`가 이미 있다 — 가중치는 커밋하지 않는다.
ROOT = Path(__file__).resolve().parent.parent / "checkpoints"
RECORD = "run.json"
WEIGHTS = "model.pt"


def _dir(run_id: str) -> Path:
    # run_id는 URL path에서 그대로 들어온다. '../..'로 바깥을 rmtree하게 두면 안 된다.
    if not run_id.isalnum():
        raise ValueError(f"런 id가 아니다: {run_id!r}")
    return ROOT / run_id


def ckpt_path(run_id: str) -> Path:
    """가중치를 쓸 자리. 실행부가 이걸 받아 `torch.save`한다."""
    d = _dir(run_id)
    d.mkdir(parents=True, exist_ok=True)
    return d / WEIGHTS


def _read(f: Path) -> dict:
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}  # 반쯤 쓰인 파일 하나가 목록 전체를 죽이면 안 된다


def save(snap: dict) -> None:
    """런 스냅샷을 덮어쓴다. 런이 시작할 때 한 번, status가 바뀔 때마다 한 번.

    metric마다 쓰지 않는다 — 초당 수십 번 디스크다. status 이벤트는 런당 두세 번이고
    그때 `last`가 같이 실려 나가므로 최종 loss/acc는 남는다.
    """
    d = _dir(snap["id"])
    d.mkdir(parents=True, exist_ok=True)
    f = d / RECORD
    created = _read(f).get("created") or time()
    f.write_text(json.dumps({**snap, "created": created}, ensure_ascii=False), encoding="utf-8")


def records(current_id: str | None = None) -> list[dict]:
    """최신 버전부터. 그래프까지 다 실어 보낸다 — 목록에서 바로 복원할 수 있게.

    ponytail: 페이지네이션 없음. 그래프가 수 KB라 수십 개까지는 한 번에 보내는 게 싸다.
    """
    out = []
    for f in ROOT.glob(f"*/{RECORD}"):
        r = _read(f)
        if not r.get("id"):
            continue
        # 서버가 런 도중 죽으면 status가 "running"으로 얼어붙는다. 지금 도는 런이 아니면 유령이다.
        if r.get("status") == "running" and r["id"] != current_id:
            r["status"] = "interrupted"
        r["has_weights"] = (f.parent / WEIGHTS).exists()
        out.append(r)
    # id로 tie-break해서 전순서를 만든다. 같은 순간에 만들어진 런은 순서에 의미가 없지만,
    # 목록이 호출마다 뒤바뀌면 UI가 깜빡인다 (glob 순서는 보장이 없다).
    out.sort(key=lambda r: (r.get("created", 0), r["id"]), reverse=True)
    return out


def delete(run_id: str) -> bool:
    """그래프와 가중치를 함께 지운다. 한쪽만 남기지 않는다."""
    d = _dir(run_id)
    if not (d / RECORD).exists():
        return False
    shutil.rmtree(d)
    return True


if __name__ == "__main__":
    import tempfile

    ROOT = Path(tempfile.mkdtemp())

    assert records() == [], "빈 디렉터리는 빈 목록"

    snap = {"id": "abc123", "status": "running", "graph": {"nodes": [], "edges": []}, "last": None}
    save(snap)
    (rec,) = records(current_id="abc123")
    assert rec["graph"] == snap["graph"], "그래프가 레코드에 실려 있어야 한다"
    assert rec["has_weights"] is False, "아직 학습이 안 끝났으니 가중치가 없다"
    created = rec["created"]

    # status가 바뀌면 덮어쓰지만 created는 유지된다
    save({**snap, "status": "done", "last": {"step": 10, "epoch": 1, "loss": 0.1}})
    (rec,) = records(current_id="abc123")
    assert rec["status"] == "done" and rec["last"]["loss"] == 0.1
    assert rec["created"] == created, "created는 첫 저장 시점 그대로"

    # 가중치는 ckpt_path에 들어오고, 쌍이 같은 폴더다
    p = ckpt_path("abc123")
    p.write_bytes(b"fake state_dict")
    assert p.parent == (ROOT / "abc123") and (p.parent / RECORD).exists(), "쌍이 같은 폴더"
    assert records()[0]["has_weights"] is True

    # 서버가 런 도중 죽은 흔적 -> 현재 런이 아니면 interrupted로 보고한다
    save({"id": "dead99", "status": "running", "graph": None})
    byid = {r["id"]: r for r in records(current_id="abc123")}
    assert byid["dead99"]["status"] == "interrupted"
    assert byid["abc123"]["status"] == "done", "현재 런은 안 건드린다"
    assert [r["id"] for r in records()] == ["dead99", "abc123"], "최신 버전이 먼저"

    # 삭제는 가중치까지 같이
    assert delete("abc123") is True
    assert not (ROOT / "abc123").exists() and len(records()) == 1
    assert delete("abc123") is False, "없는 버전 삭제는 조용히 False"

    # path traversal은 거부한다. URL에서 바로 들어오는 값이다.
    for bad in ["..", "../..", "a/b", "a.b", ""]:
        try:
            delete(bad)
            raise AssertionError(f"{bad!r}가 통과했다")
        except ValueError:
            pass

    shutil.rmtree(ROOT)
    print("history.py self-check OK")
