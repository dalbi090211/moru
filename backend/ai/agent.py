"""자연어 -> command JSON.

**PyTorch 코드도, 그래프 전체도 아니고 command를 뱉게 한다** (CLAUDE.md 1번).
사람의 GUI 조작과 AI 편집이 같은 `applyCommand`를 타야 검증·undo·히스토리가
AI 편집에도 공짜로 붙는다. 출력 스키마는 `backend/commands.py`의 `Command`
그대로라서, op를 추가하면 여기 프롬프트를 안 고쳐도 모델이 쓸 수 있게 된다.

애매한 요청이면 바로 적용하지 않고 후보 2~3개를 돌려준다 (CLAUDE.md 9번).
고르는 건 사람이다.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import get_args

from pydantic import BaseModel, Field

from commands import Command
from schema import Graph, Node

from . import openai_compat

# anthropic을 쓸 때의 기본 모델. MORU_AI_MODEL이 있으면 그쪽이 이긴다.
MODEL = "claude-opus-5"
# backend/ 안이다. sidecar만 키를 읽으므로 읽는 쪽 옆에 둔다 — 루트에도 두면
# 어느 쪽이 먹는지 헷갈린다.
BACKEND = Path(__file__).resolve().parent.parent


class AiUnavailable(Exception):
    """키가 없거나 SDK가 안 깔렸다. 서버가 사람이 읽을 메시지로 바꿔서 돌려준다."""


class Proposal(BaseModel):
    label: str = Field(description="버튼에 뜰 짧은 이름. 예: 'conv 2개 추가'")
    reason: str = Field(description="왜 이렇게 하는지 한 줄. 후보가 여럿일 때 고르는 근거가 된다.")
    commands: list[Command] = Field(description="순서대로 적용된다. 통째로 undo 한 칸이 된다.")


class Reply(BaseModel):
    message: str = Field(description="사람에게 하는 말. 후보 설명이 아니라 대화체 한두 문장.")
    proposals: list[Proposal] = Field(
        description="편집 후보. 요청이 명확하면 1개, 애매하면 2~3개. 편집이 필요 없으면 빈 리스트."
    )


# ── 프롬프트 ──────────────────────────────────────────────────────────


def _type_name(annotation) -> str:
    # list[int]는 __name__이 "list"라 차원이 사라진다. 제네릭은 str()이 낫다.
    if get_args(annotation):
        return str(annotation).replace("typing.", "")
    return getattr(annotation, "__name__", None) or str(annotation)


def _node_catalog() -> str:
    """노드 목록을 스키마에서 뽑는다. 손으로 적으면 노드를 추가할 때마다 어긋난다."""
    lines = []
    for model in get_args(get_args(Node)[0]):  # Annotated[Union[...], Field] -> 멤버들
        kind = get_args(model.model_fields["type"].annotation)[0]  # Literal["conv2d"] -> "conv2d"
        params = []
        for name, field in model.model_fields.items():
            if name in ("id", "ui", "type"):
                continue
            default = "" if field.is_required() else f" = {field.default!r}"
            params.append(f"{name}: {_type_name(field.annotation)}{default}")
        lines.append(f"- {kind}({', '.join(params) or '파라미터 없음'})")
    return "\n".join(lines)


# `{catalog}`만 끼워 넣는다. .format()을 쓰면 아래 JSON 예시의 중괄호를 필드로 읽고 터진다.
SYSTEM = """너는 신경망 그래프 에디터의 편집 도우미다. 사용자의 말을 편집 command로 바꾼다.

## 노드 종류
{catalog}

`dataset`은 사용자가 파일을 놓아서 만드는 입력이다. path/kind/shape/classes를 수정하거나 임의로 만들지 마라.
`input`은 shape을 직접 들고 있는 시작점이다(배치 차원 제외). `flatten`은 전부 곱해서 1D로,
`linear`는 1D만 받고, `conv2d`/`maxpool2d`는 3D(C,H,W)만 받는다.

## 그래프 규칙 — 어기면 앱이 command를 거부한다
- 노드당 입력은 **1개**다. 이미 입력이 있는 노드에 또 연결할 수 없다 (다입력 노드는 아직 없다).
- 사이클을 만들 수 없다.
- 노드 id는 그래프 안에서 유일해야 한다. 새 노드는 `conv2`, `relu3`처럼 타입+숫자로 짓는다.
- 새 노드에는 `ui` 좌표를 준다. 체인은 세로로 130씩 내려가고, 기존 노드와 안 겹치게 둔다.

## command 고르는 법
- 체인 중간에 끼워 넣는 건 `insert_nodes` **하나뿐이다.** 이것 하나가 배선을 전부 끝낸다:
  `after` 노드에서 나가던 엣지를 끊고 → 새 노드들을 순서대로 잇고 → 마지막 새 노드를
  원래 뒤에 있던 노드에 다시 붙인다.

  **`insert_nodes` 뒤에 `disconnect`나 `connect`를 덧붙이지 마라.** 이미 끊긴 엣지를 또
  끊으려 들면 후보 전체가 버려진다. 가장 흔한 실수다.

  맞음: [{"op": "insert_nodes", "after": "input", "nodes": [A, B]}]
  틀림: [{"op": "insert_nodes", "after": "input", "nodes": [A, B]},
         {"op": "disconnect", "src": "input", "dst": "flatten"},
         {"op": "connect", "src": "input", "dst": "A"}]

- 파라미터만 바꾸는 건 `set_param`. 노드를 지웠다 다시 만들지 마라 (가중치와 무관하게 id가 바뀐다).
- `move_node`는 사람이 드래그할 때 쓰는 것이다. 쓰지 마라.
- **학습 설정(epochs, lr, batch_size)은 바꿀 수 없다.** 그래프 노드가 아니라 별도 필드고
  이걸 건드리는 command가 없다. `set_param`에 `"id": "train"` 같은 걸 쓰면 없는 노드라고
  튕긴다. 학습 설정 이야기가 나오면 proposals를 비우고 message로만 답해라.

## 후보를 몇 개 낼지
- "conv 2개 넣어줘", "출력 10으로" 처럼 **답이 하나면 후보 1개**를 낸다.
- "정확도 올려줘", "화질 깔끔하게" 처럼 **답이 여럿이면 후보 2~3개**를 내고 사람이 고르게 한다.
  후보끼리는 서로 다른 접근이어야 한다 (용량을 키운다 / 정규화를 넣는다 / 학습을 더 돌린다).
- 편집이 필요 없는 질문이면 proposals를 비우고 message로만 답한다.

shape이 안 맞는 편집은 앱이 거부하고 노드가 빨개진다. 낼 때 미리 계산해 봐라.
한국어로 답한다."""


def _context(graph: Graph, shapes: dict | None, error: str | None, run: dict | None) -> str:
    """모델에게 주는 현재 상태. 그래프만으로는 진단 요청을 못 푼다 (CLAUDE.md 9번)."""
    parts = [f"## 현재 그래프\n```json\n{graph.model_dump_json(indent=2, exclude_none=True)}\n```"]
    if shapes:
        parts.append("## 추론된 출력 shape\n" + "\n".join(f"- {k}: {v}" for k, v in shapes.items()))
    if error:
        parts.append(f"## 지금 이 그래프는 컴파일이 안 된다\n{error}")
    if run:
        last = run.get("last") or {}
        parts.append(
            "## 마지막 학습\n"
            f"- 상태: {run.get('status')}\n"
            f"- step {last.get('step')} / loss {last.get('loss')} / acc {last.get('acc')}\n"
            # ponytail: 출력 샘플 이미지는 아직 sidecar가 안 만든다. 체커보드·뿌연 출력·
            # 정규화 불일치는 이 숫자들만으론 구분이 안 된다 — 이미지가 붙으면 여기 얹는다.
        )
    return "\n\n".join(parts)


# ── 호출 ──────────────────────────────────────────────────────────────


def _load_env() -> None:
    """backend/.env에서 키를 읽는다. python-dotenv를 넣을 만큼의 일이 아니다.
    이미 환경변수에 있으면 그쪽이 이긴다 (setdefault).
    Tauri 셸(11번)이 붙으면 OS 키체인으로 간다."""
    path = BACKEND / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        key = key.strip()
        if sep and key and not key.startswith("#"):
            os.environ.setdefault(key, value.strip().strip("\"'"))


_client = None


def _get_client():
    global _client
    if _client is not None:
        return _client
    _load_env()
    try:
        import anthropic
    except ImportError as e:  # pragma: no cover - 의존성이 빠졌을 때만
        raise AiUnavailable("anthropic SDK가 없다. `uv sync`를 돌려라.") from e
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        raise AiUnavailable(
            "모델이 설정되지 않았다. backend/.env에 ANTHROPIC_API_KEY를 넣거나, "
            "로컬 모델을 쓰려면 MORU_AI_BASE_URL과 MORU_AI_MODEL을 채워라."
        )
    _client = anthropic.Anthropic()
    return _client


# ── 응답 파싱 ─────────────────────────────────────────────────────────
# 로컬 모델은 스키마를 줘도 주변에 군더더기를 붙인다. 두 가지가 압도적으로 흔해서
# 여기서 벗긴다 — 안 벗기면 "스키마에 안 맞음"으로 보이지만 사실은 JSON이 멀쩡하다.

_THINK = re.compile(r"<think>.*?</think>\s*", re.S)  # qwen3, deepseek-r1 류
_FENCE = re.compile(r"\A\s*```(?:json)?\s*|\s*```\s*\Z")  # ```json ... ```


def _parse_reply(text: str) -> Reply:
    cleaned = _FENCE.sub("", _THINK.sub("", text)).strip()
    try:
        return Reply.model_validate_json(cleaned)
    except ValueError as e:
        raise AiUnavailable(
            "모델이 스키마에 안 맞는 걸 뱉었다. 작은 모델이면 흔하다 — "
            f"더 큰 모델이나 instruct 계열로 바꿔봐라. 받은 것: {cleaned[:300]}"
        ) from e


Turn = dict  # {"role": "user"|"assistant", "content": str}


def propose(
    message: str,
    graph: Graph,
    history: list[Turn] | None = None,
    shapes: dict | None = None,
    error: str | None = None,
    run: dict | None = None,
) -> Reply:
    """한 턴. 편집을 적용하지는 않는다 — 후보를 돌려줄 뿐이고 고르는 건 사람이다.

    provider는 `MORU_AI_BASE_URL`이 있으면 OpenAI 호환(Ollama/LM Studio), 없으면 anthropic이다.
    """
    _load_env()
    system = SYSTEM.replace("{catalog}", _node_catalog())
    messages = [
        *(history or []),
        {"role": "user", "content": f"{_context(graph, shapes, error, run)}\n\n## 요청\n{message}"},
    ]

    base_url = os.environ.get("MORU_AI_BASE_URL", "").strip()
    return _call_openai(base_url, system, messages) if base_url else _call_anthropic(system, messages)


def _call_openai(base_url: str, system: str, messages: list[Turn]) -> Reply:
    model = os.environ.get("MORU_AI_MODEL", "").strip()
    if not model:
        raise AiUnavailable(
            "MORU_AI_BASE_URL은 있는데 MORU_AI_MODEL이 없다. "
            "`ollama list`나 LM Studio에서 모델 이름을 확인해 backend/.env에 넣어라."
        )
    try:
        timeout = float(os.environ.get("MORU_AI_TIMEOUT", "180"))
    except ValueError:
        timeout = 180.0

    try:
        text = openai_compat.chat(
            base_url=base_url,
            model=model,
            # 로컬 서버는 대개 아무 값이나 받는다. 진짜 키가 필요한 게이트웨이면 .env에 넣는다.
            api_key=os.environ.get("MORU_AI_API_KEY", "local"),
            system=system,
            messages=messages,
            schema=Reply.model_json_schema(),
            schema_name="moru_reply",
            timeout=timeout,
        )
    except openai_compat.CallFailed as e:
        raise AiUnavailable(str(e)) from e
    return _parse_reply(text)


def _call_anthropic(system: str, messages: list[Turn]) -> Reply:
    client = _get_client()
    model = os.environ.get("MORU_AI_MODEL", "").strip() or MODEL

    import anthropic  # _get_client가 이미 통과시켰으므로 여기선 있다

    try:
        # 스키마는 output_format이 강제한다. Opus 5는 thinking이 기본으로 켜져 있어서 안 넘긴다.
        response = client.messages.parse(
            model=model,
            max_tokens=16000,
            system=system,
            messages=messages,
            output_format=Reply,
        )
    # SDK 예외를 그대로 올리면 500 스택트레이스가 뜬다. 사람이 뭘 해야 하는지로 바꾼다 —
    # 키가 틀린 것, 크레딧이 없는 것, 그냥 느린 것은 서로 다른 문제다.
    except anthropic.AuthenticationError as e:
        raise AiUnavailable(f"키가 거부됐다. backend/.env를 확인해라. ({e.message})") from e
    except anthropic.RateLimitError as e:
        raise AiUnavailable(f"요청이 너무 잦다. 잠시 후 다시. ({e.message})") from e
    except anthropic.APIStatusError as e:
        # 크레딧 부족이 여기로 온다 (400 invalid_request_error).
        # e.message는 응답 전문을 그대로 문자열로 물고 있어서 패널에 넣으면 안 읽힌다.
        body = e.body if isinstance(e.body, dict) else {}
        detail = body.get("error", {}).get("message") or e.message
        raise AiUnavailable(f"모델이 거절했다 ({e.status_code}): {detail}") from e
    except anthropic.APIConnectionError as e:
        raise AiUnavailable(f"모델 서버에 못 붙었다: {e}") from e

    if response.stop_reason == "refusal":
        raise AiUnavailable("모델이 응답을 거부했다.")
    return response.parsed_output
