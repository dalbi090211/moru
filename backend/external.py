"""밖에서 돌고 있는 모델 하나를 구경한다. **읽기만 한다** — 런을 소유하지도, 멈추지도 않는다.

runs.py의 런은 moru가 컴파일한 그래프를 moru가 학습시키는 것이고, 여기 있는 건 남이
학습시키는 모델이다. 파일 두 가지만 읽는다:

    구조     structure.py가 뽑은 JSON. 경로는 환경변수 MORU_STRUCTURE
    진행     그 JSON의 training_dir 아래 <런>/metrics.jsonl (한 줄 = 한 기록)
             있으면 <런>/run.json {start_step, stop_step}, 끝나면 <런>/report.json {status}

경로를 HTTP로 받지 않는다. CORS가 열려 있어서, 받으면 아무 웹페이지나 이 PC의 파일을
읽을 수 있게 된다. 띄우는 사람이 환경변수로 정한 파일만 나간다.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

ENV = "MORU_STRUCTURE"
STALE_SECONDS = 180  # 체크포인트 저장이 몇 초 걸린다. 그보다 넉넉하게
MAX_POINTS = 2000


class NoStructure(Exception):
    """볼 모델이 지정되지 않았거나 파일이 없다."""


def structure() -> dict:
    path = os.environ.get(ENV)
    if not path:
        raise NoStructure(f"환경변수 {ENV}에 구조 JSON 경로를 지정할 것.")
    try:
        g = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise NoStructure(f"구조 파일을 못 읽었다: {e}") from e
    if not isinstance(g, dict) or g.get("format") != "moru.structure":
        raise NoStructure(f"구조 파일이 아니다: {path}")
    return g


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # 없거나, 쓰는 도중이거나
        return {}


def _rows(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:  # 마지막 줄을 쓰는 도중에 읽었다. 다음 폴링이 가져간다
            break
    return rows


def progress(after: int = -1, now: float | None = None) -> dict | None:
    """가장 최근 런. `after`보다 뒤 스텝만 돌려준다. 런이 없으면 None."""
    root = structure().get("training_dir")
    logs = list(Path(root).glob("*/metrics.jsonl")) if root else []
    if not logs:
        return None
    log = max(logs, key=lambda p: p.stat().st_mtime)
    rows = _rows(log)
    report, run = _json(log.with_name("report.json")), _json(log.with_name("run.json"))
    age = (time.time() if now is None else now) - log.stat().st_mtime
    status = report.get("status") or ("training" if age < STALE_SECONDS else "stalled")

    fresh = [r for r in rows if r["step"] > after]
    stride = -(-len(fresh) // MAX_POINTS) or 1
    points = fresh[::stride]
    if fresh and points[-1] is not fresh[-1]:
        points.append(fresh[-1])
    return {
        "run": log.parent.name,
        "status": status,
        "start_step": run.get("start_step", report.get("start_step")),
        "stop_step": run.get("stop_step", report.get("stop_step")),
        "last": rows[-1] if rows else None,
        "points": points,
    }


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    os.environ.pop(ENV, None)
    try:
        structure()
        raise AssertionError("지정이 없는데 통과했다")
    except NoStructure:
        pass

    with TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        (data / "run_a").mkdir(parents=True)
        f = Path(tmp) / "s.json"
        os.environ[ENV] = str(f)
        f.write_text('{"nodes": []}', encoding="utf-8")
        try:
            structure()
            raise AssertionError("구조 파일이 아닌데 통과했다")
        except NoStructure:
            pass
        f.write_text(json.dumps({"format": "moru.structure", "training_dir": str(data)}), encoding="utf-8")
        assert progress() is None, "런이 아직 없다"

        log = data / "run_a/metrics.jsonl"
        log.write_text("".join(json.dumps({"step": s, "loss": 1.0}) + "\n" for s in range(10, 5010, 10))
                       + '{"step": 50', encoding="utf-8")  # 쓰다 만 줄
        (data / "run_a/run.json").write_text('{"start_step": 0, "stop_step": 9000}', encoding="utf-8")
        p = progress()
        assert p["status"] == "training" and p["stop_step"] == 9000 and p["last"]["step"] == 5000
        assert [r["step"] for r in progress(after=4980)["points"]] == [4990, 5000]
        assert progress(after=5000)["points"] == []
        assert progress(now=time.time() + STALE_SECONDS + 60)["status"] == "stalled"
        MAX_POINTS = 7
        thin = progress()["points"]
        assert len(thin) <= 8 and thin[-1]["step"] == 5000, "솎아도 마지막 점은 남는다"
        (data / "run_a/report.json").write_text('{"status": "complete"}', encoding="utf-8")
        assert progress()["status"] == "complete"
    print("external.py self-check OK")
