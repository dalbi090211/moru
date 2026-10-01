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

# .format()이 아니라 .replace()다 — 프롬프트 안의 JSON 예시 중괄호를 필드로 읽으면 터진다.
prompt = SYSTEM.replace("{catalog}", catalog)
assert "{catalog}" not in prompt
assert "- conv2d(" in prompt, "카탈로그가 안 끼워졌다"
assert '{"op": "insert_nodes"' in prompt, "insert_nodes 예시가 사라졌다"
# 측정된 실패 두 가지를 프롬프트가 실제로 말하고 있는가
assert "덧붙이지 마라" in prompt, "insert_nodes 뒤 중복 배선 경고가 없다"
assert "학습 설정" in prompt, "epochs/lr은 못 바꾼다는 말이 없다"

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

# ── OpenAI 호환 어댑터 ───────────────────────────────────────────────
# 네트워크를 타지 않는다. urlopen을 가짜로 바꿔서 "무엇을 보내는가"만 본다.
from ai import openai_compat

_FAKE_REPLY = json.dumps({
    "message": "conv를 하나 넣자.",
    "proposals": [{"label": "conv 추가", "reason": "표현력", "commands": [
        {"op": "set_param", "id": "fc1", "key": "out_features", "value": 64},
    ]}],
}, ensure_ascii=False)

sent: dict = {}


class _FakeResponse:
    def __init__(self, content):
        self._body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _fake_urlopen(content):
    def urlopen(request, timeout=None):
        sent["url"] = request.full_url
        sent["timeout"] = timeout
        sent["headers"] = dict(request.header_items())
        sent["body"] = json.loads(request.data.decode("utf-8"))
        return _FakeResponse(content)
    return urlopen


real_urlopen = openai_compat.urllib.request.urlopen
openai_compat.urllib.request.urlopen = _fake_urlopen(_FAKE_REPLY)

# base_url 끝의 슬래시가 있든 없든 같은 곳으로 간다
for base in ("http://127.0.0.1:11434/v1", "http://127.0.0.1:11434/v1/"):
    openai_compat.chat(base_url=base, model="m", api_key="local", system="s",
                       messages=[{"role": "user", "content": "u"}], schema={"type": "object"})
    assert sent["url"] == "http://127.0.0.1:11434/v1/chat/completions", sent["url"]

assert sent["body"]["messages"][0] == {"role": "system", "content": "s"}, "system이 맨 앞이 아니다"
assert sent["body"]["stream"] is False
# 스키마를 안 보내면 로컬 모델 JSON이 계속 깨진다 (CLAUDE.md 알려진 함정)
assert sent["body"]["response_format"]["type"] == "json_schema"
assert sent["body"]["response_format"]["json_schema"]["schema"] == {"type": "object"}

# ── provider 분기 + 응답 파싱 ────────────────────────────────────────
agent.BACKEND = pathlib.Path(tempfile.gettempdir()) / "moru-no-such-dir"  # .env 안 읽게
os.environ["MORU_AI_BASE_URL"] = "http://127.0.0.1:11434/v1"
os.environ["MORU_AI_MODEL"] = "qwen2.5-coder:7b"

reply = agent.propose("fc1을 64로", g)
assert sent["body"]["model"] == "qwen2.5-coder:7b", "모델 이름이 안 실렸다"
assert reply.proposals[0].commands[0].root.value == 64
assert "## 현재 그래프" in sent["body"]["messages"][1]["content"], "컨텍스트가 안 실렸다"
assert sent["timeout"] == 180.0

# 로컬 모델이 흔히 붙이는 군더더기를 벗긴다
for wrapped in (
    f"```json\n{_FAKE_REPLY}\n```",
    f"<think>음... conv가 낫겠다</think>\n{_FAKE_REPLY}",
    f"<think>길게 생각</think>\n```json\n{_FAKE_REPLY}\n```",
):
    assert agent._parse_reply(wrapped).proposals[0].label == "conv 추가", wrapped[:40]

# 못 읽을 걸 뱉으면 사람이 뭘 할지 아는 메시지로 바뀐다
try:
    agent._parse_reply("미안하지만 그건 좀")
    raise AssertionError("쓰레기가 통과했다")
except agent.AiUnavailable as e:
    assert "받은 것" in str(e)

# BASE_URL만 있고 MODEL이 없으면 바로 말해준다 (조용히 anthropic으로 새지 않는다)
del os.environ["MORU_AI_MODEL"]
try:
    agent.propose("x", g)
    raise AssertionError("MODEL 없이 통과했다")
except agent.AiUnavailable as e:
    assert "MORU_AI_MODEL" in str(e)

# 못 붙으면 서버가 안 떠 있다는 걸 알려준다
openai_compat.urllib.request.urlopen = real_urlopen
os.environ["MORU_AI_MODEL"] = "m"
os.environ["MORU_AI_BASE_URL"] = "http://127.0.0.1:1/v1"  # 아무도 안 듣는 포트
os.environ["MORU_AI_TIMEOUT"] = "2"
try:
    agent.propose("x", g)
    raise AssertionError("죽은 포트에 붙었다")
except agent.AiUnavailable as e:
    assert "못 붙었다" in str(e), e

print("ai/check.py OK")
