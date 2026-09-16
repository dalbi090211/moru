"""uv run python -m ai.check — 키 없이 도는 부분만 본다.

모델을 부르지 않는다. 깨지기 쉬운 건 호출이 아니라 그 앞뒤다:
프롬프트 조립, 출력 스키마, 그리고 파싱된 command가 진짜 Command인가.
"""

import json
import os
import pathlib
import tempfile

from anthropic.lib._parse._transform import transform_schema

from ai import agent
from ai.agent import SYSTEM, Reply, _context, _node_catalog
from schema import Graph

# ── 노드 카탈로그는 스키마에서 나온다 ────────────────────────────────
catalog = _node_catalog()
for kind in ("input", "conv2d", "linear", "relu", "maxpool2d", "flatten"):
    assert f"- {kind}(" in catalog, f"카탈로그에 {kind}가 없다:\n{catalog}"
assert "shape: list[int]" in catalog, f"list[int]의 차원이 사라졌다:\n{catalog}"
assert "kernel_size: int = 3" in catalog, f"기본값이 안 붙었다:\n{catalog}"

prompt = SYSTEM.format(catalog=catalog)
assert "{catalog}" not in prompt
assert "insert_nodes" in prompt

# ── 출력 스키마가 structured output이 받는 모양인가 ──────────────────
# pydantic의 discriminated union은 oneOf로 나오는데 그건 지원 목록에 없다.
# SDK가 anyOf로 바꿔주는 것에 기대고 있으니, 그게 깨지면 여기서 잡는다.
sent = json.dumps(transform_schema(Reply.model_json_schema()))
assert "oneOf" not in sent, "oneOf가 그대로 나간다 — structured output이 거부한다"
assert "additionalProperties" in sent

# ── 모델이 뱉을 법한 응답이 Command로 파싱되는가 ─────────────────────
reply = Reply.model_validate({
    "message": "conv를 하나 끼워 넣었다.",
    "proposals": [{
        "label": "conv 1개 추가",
        "reason": "채널을 늘려 표현력을 올린다.",
        "commands": [
            {"op": "insert_nodes", "after": "input", "nodes": [
                {"id": "conv9", "type": "conv2d", "out_channels": 32, "kernel_size": 3,
                 "padding": 1, "ui": {"x": 0, "y": 65}},
            ]},
            {"op": "set_param", "id": "fc1", "key": "out_features", "value": 10},
            {"op": "set_param", "id": "pool1", "key": "stride", "value": None},
            {"op": "delete", "ids": ["relu1"]},
        ],
    }],
})
ops = [c.root.op for c in reply.proposals[0].commands]
assert ops == ["insert_nodes", "set_param", "set_param", "delete"], ops
node = reply.proposals[0].commands[0].root.nodes[0]
assert node.type == "conv2d" and node.out_channels == 32, "node가 제 타입으로 안 풀렸다"

# 모르는 op는 튕긴다 (모델이 지어내면 여기서 걸려야 한다)
try:
    Reply.model_validate({"message": "", "proposals": [{"label": "x", "reason": "y",
                          "commands": [{"op": "rename_node", "id": "a", "to": "b"}]}]})
    raise AssertionError("모르는 op가 통과했다")
except ValueError:
    pass

# ── 컨텍스트에 진단 재료가 실리는가 (CLAUDE.md 9번) ──────────────────
g = Graph.model_validate({
    "nodes": [{"id": "input", "type": "input", "shape": [1, 28, 28]},
              {"id": "flatten", "type": "flatten"},
              {"id": "fc1", "type": "linear", "out_features": 10}],
    "edges": [{"src": "input", "dst": "flatten"}, {"src": "flatten", "dst": "fc1"}],
})
ctx = _context(g, {"fc1": [10]}, None, {"status": "done", "last": {"step": 938, "loss": 0.21, "acc": 0.97}})
assert '"id": "fc1"' in ctx and "fc1: [10]" in ctx
assert "0.97" in ctx and "938" in ctx, "학습 결과가 안 실리면 진단 요청을 못 푼다"
assert "컴파일이 안 된다" not in ctx

broken = _context(g, None, "'fc1'(linear)는 1D 입력이 필요하다", None)
assert "컴파일이 안 된다" in broken and "마지막 학습" not in broken

# ── .env 읽기 ────────────────────────────────────────────────────────
# 키를 못 읽으면 앱이 아니라 사용자가 헤맨다. 주석/빈 줄/따옴표를 여기서 못 넘기면
# "분명히 넣었는데 503"이 된다.
with tempfile.TemporaryDirectory() as tmp:
    agent.BACKEND = pathlib.Path(tmp)
    (agent.BACKEND / ".env").write_text(
        '# 주석\n\nMORU_CHECK_KEY="따옴표 안"\nMORU_CHECK_PLAIN=값\nMORU_CHECK_EQ=a=b\n',
        encoding="utf-8",
    )
    os.environ["MORU_CHECK_EXISTING"] = "환경변수가_이긴다"
    (agent.BACKEND / ".env").write_text(
        (agent.BACKEND / ".env").read_text(encoding="utf-8") + "MORU_CHECK_EXISTING=파일이_졌다\n",
        encoding="utf-8",
    )
    agent._load_env()

assert os.environ["MORU_CHECK_KEY"] == "따옴표 안", "따옴표가 안 벗겨졌다"
assert os.environ["MORU_CHECK_PLAIN"] == "값"
assert os.environ["MORU_CHECK_EQ"] == "a=b", "값 안의 =에서 잘렸다"
assert os.environ["MORU_CHECK_EXISTING"] == "환경변수가_이긴다", "setdefault가 아니다"
assert "# 주석" not in os.environ

# 파일이 없어도 조용히 넘어간다 (.env는 선택이다 — 환경변수로 export해도 된다)
with tempfile.TemporaryDirectory() as tmp:
    agent.BACKEND = pathlib.Path(tmp)
    agent._load_env()

print("ai/check.py OK")
