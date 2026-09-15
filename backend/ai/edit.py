"""자연어 요청 -> command JSON.

핵심은 **AI에게 PyTorch 코드를 시키지 않는 것**이다. schema.py의 Command를 그대로
structured output 스키마로 넘기면 모르는 op나 모르는 노드 타입은 애초에 생성되지 않고,
나온 command는 사람이 GUI로 편집할 때와 똑같이 applyCommand를 탄다.
검증·undo·히스토리가 전부 공짜로 따라온다 (CLAUDE.md 1번).

자체 점검 (API를 부르지 않는다, 요금 안 나감):
    uv run python -m ai.edit
"""

from __future__ import annotations

import json
import os
from functools import cache
from typing import Literal

from anthropic import Anthropic
from dotenv import load_dotenv
from pydantic import BaseModel

from schema import Command, Graph

MODEL = "claude-opus-5"

SYSTEM = """\
너는 신경망 그래프 비주얼 에디터의 편집 어시스턴트다.
사용자의 자연어 요청을 그래프 편집 command로 옮긴다.

## 지켜야 하는 규칙

- **노드당 입력은 최대 1개다.** 다입력 노드(Add, Concat)가 아직 없으므로 residual 연결이나
  Inception 같은 병렬 브랜치는 만들 수 없다. 그런 요청을 받으면 commands를 비우고
  왜 안 되는지 message로 말해라.
- input 노드는 정확히 1개, 출력 노드(뒤에 아무것도 없는 노드)도 정확히 1개다.
- 사이클을 만들지 마라.
- 새 노드의 id는 기존 id와 겹치면 안 된다.
- **ui 좌표(x, y)는 넣지 마라.** 앱이 알아서 배치한다.
- 체인 중간에 노드를 끼워 넣을 때는 `insert_nodes` 하나를 써라.
  delete/connect/disconnect를 손으로 조합하지 마라.
- 파라미터만 바꾸면 되는 요청은 `set_param` 하나로 끝내라. 노드를 다시 만들지 마라.

## shape 규칙

- conv2d와 maxpool2d는 3D 입력 (채널, 높이, 너비)을 받는다.
- linear는 1D 입력을 받는다. 3D에서 오려면 사이에 flatten이 필요하다.
- conv/pool 출력 크기 = floor((입력 + 2*padding - kernel) / stride) + 1.
  이게 1보다 작아지면 커널이 입력보다 큰 것이라 앱이 거부한다.
- 데이터셋은 MNIST 고정이다. input shape은 [1, 28, 28]이고
  마지막 linear의 out_features는 10이어야 학습이 돈다.

## 답할 때

- message는 한국어로 한두 문장. 무엇을 바꿨는지만 말해라.
- 요청이 애매하거나 어느 노드를 말하는지 모르겠으면 **추측하지 말고** commands를 비운 채
  message로 되물어라. 잘못된 편집보다 되묻는 쪽이 낫다.
- 진단 요청("loss가 안 떨어져")에는 아래 학습 런 정보를 근거로 답해라.
  근거가 부족하면 그렇다고 말해라.
"""


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class EditRequest(BaseModel):
    graph: Graph
    #  캔버스가 이미 추론해 화면에 그리고 있는 값. 서버에서 다시 계산하지 않는다 —
    #  AI를 부르는 순간은 대개 그래프가 깨져 있을 때라 compile_graph는 못 쓴다.
    shapes: dict[str, list[int]] = {}
    errors: dict[str, str] = {}
    history: list[Turn] = []
    message: str


class Edit(BaseModel):
    """AI가 뱉는 것 전부. 이 모델이 그대로 structured output 스키마가 된다."""

    message: str
    #  기본값을 주지 않는다. 필수 필드라야 모델이 "편집 없음"을 []로 명시하게 되고,
    #  깜빡 빠뜨린 것과 일부러 안 고친 것이 구분된다.
    commands: list[Command]


def build_context(req: EditRequest, run: dict | None) -> str:
    """프롬프트의 사용자 쪽 블록. 네트워크를 안 타므로 자체 점검이 여기까지 확인한다."""
    parts = [
        "## 현재 그래프",
        "```json",
        json.dumps(req.graph.model_dump(exclude_none=True), ensure_ascii=False, indent=2),
        "```",
    ]

    if req.shapes or req.errors:
        lines = [f"- {nid}: {shape}" for nid, shape in req.shapes.items()]
        lines += [f"- {nid}: **오류** — {msg}" for nid, msg in req.errors.items()]
        parts += ["## 노드별 출력 shape (배치 차원 제외)", "\n".join(lines)]

    if run:
        info, last = run.get("info") or {}, run.get("last") or {}
        line = f"- 상태: {run['status']}"
        if run.get("error"):
            line += f" ({run['error']})"
        lines = [line]
        if info:
            lines.append(
                f"- {info.get('device')} / epochs={info.get('epochs')} / "
                f"steps_per_epoch={info.get('steps_per_epoch')} / "
                f"파라미터 {info.get('params'):,}개"
            )
        if last:
            at = f"epoch {last.get('epoch')} step {last.get('step')}"
            if last.get("loss") is not None:
                lines.append(f"- 마지막 loss: {last['loss']:.4f} ({at})")
            if last.get("acc") is not None:
                lines.append(f"- 마지막 test accuracy: {last['acc']:.4f} ({at})")
        parts += ["## 학습 런", "\n".join(lines)]

    parts += ["## 요청", req.message]
    return "\n\n".join(parts)


class MissingKey(Exception):
    """자격증명이 없다. 키 없이도 import와 자체 점검은 돌아야 하므로 여기서만 터진다."""


@cache
def _client() -> Anthropic:
    load_dotenv()  # .env의 ANTHROPIC_API_KEY. 호출 파일부터 위로 올라가며 찾는다.
    # Anthropic()은 키가 없어도 생성은 된다. 그냥 두면 요청 시점에 AuthenticationError가
    # 아니라 TypeError가 나서 500으로 샌다 — 제일 흔한 경우라 여기서 미리 잡는다.
    if not any(os.environ.get(k) for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")):
        raise MissingKey("backend/.env.example을 .env로 복사하고 ANTHROPIC_API_KEY를 채워라.")
    return Anthropic()


def propose(req: EditRequest, run: dict | None = None) -> Edit:
    """Claude에게 물어서 Edit를 받는다. 스키마는 SDK가 강제하고 검증까지 해준다."""
    messages = [{"role": t.role, "content": t.content} for t in req.history]
    messages.append({"role": "user", "content": build_context(req, run)})

    resp = _client().messages.parse(
        model=MODEL,
        max_tokens=16000,
        thinking={"type": "adaptive"},
        system=SYSTEM,
        messages=messages,
        output_format=Edit,
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        return Edit(message="모델이 이 요청에 답하지 않았다. 다르게 말해봐라.", commands=[])
    return resp.parsed_output


if __name__ == "__main__":
    # 프롬프트 조립과 응답 파싱만 본다. API는 부르지 않는다 (키도 요금도 필요 없음).
    req = EditRequest(
        graph=Graph.model_validate(
            {
                "nodes": [
                    {"id": "input", "type": "input", "shape": [1, 28, 28], "ui": {"x": 0, "y": 0}},
                    {"id": "c1", "type": "conv2d", "out_channels": 16, "kernel_size": 31},
                ],
                "edges": [{"src": "input", "dst": "c1"}],
            }
        ),
        shapes={"input": [1, 28, 28]},
        errors={"c1": "커널이 입력보다 크다."},
        history=[Turn(role="user", content="이전 질문")],
        message="conv 한 층 더 넣어줘",
    )
    run = {
        "status": "running",
        "error": None,
        "info": {"device": "cuda", "epochs": 3, "steps_per_epoch": 938, "params": 101770},
        "last": {"epoch": 2, "step": 1400, "loss": 0.1234},
    }

    ctx = build_context(req, run)
    assert '"kernel_size": 31' in ctx, "그래프가 통째로 들어가야 한다"
    assert "input: [1, 28, 28]" in ctx, "캔버스가 추론한 shape이 들어가야 한다"
    assert "커널이 입력보다 크다" in ctx, "빨간 노드의 이유가 들어가야 한다"
    assert "cuda" in ctx and "0.1234" in ctx, "진단에 쓸 런 정보가 들어가야 한다"
    assert "conv 한 층 더 넣어줘" in ctx
    assert "ui" not in json.loads(ctx.split("```json")[1].split("```")[0])["nodes"][1], (
        "exclude_none이 빈 ui를 지워야 한다"
    )

    # 런이 없으면 학습 섹션이 통째로 빠진다
    assert "## 학습 런" not in build_context(req, None)

    # 모델이 뱉을 법한 응답이 그대로 Edit로 파싱되는가
    edit = Edit.model_validate_json(
        json.dumps(
            {
                "message": "conv 한 층을 c1 뒤에 넣었다.",
                "commands": [
                    {
                        "op": "insert_nodes",
                        "after": "c1",
                        "nodes": [{"id": "c2", "type": "conv2d", "out_channels": 32}],
                    },
                    {"op": "set_param", "id": "c1", "key": "kernel_size", "value": 3},
                    {"op": "delete", "ids": ["c2"]},
                ],
            }
        )
    )
    assert edit.commands[0].nodes[0].out_channels == 32
    assert edit.commands[1].value == 3
    assert [c.op for c in edit.commands] == ["insert_nodes", "set_param", "delete"]

    # 모르는 op는 뚫리지 않는다 (structured output이 막는 그 경계)
    try:
        Edit.model_validate({"message": "", "commands": [{"op": "rm -rf", "ids": []}]})
        raise AssertionError("모르는 op가 통과했다")
    except ValueError:
        pass

    # 스키마를 AI에게 넘길 수 있는 모양인지 (SDK가 이걸 그대로 쓴다)
    assert "insert_nodes" in json.dumps(Edit.model_json_schema())
    print("ai/edit.py self-check OK")
