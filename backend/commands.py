"""편집 명령. 그래프를 바꾸는 유일한 언어다.

**적용은 프론트의 `applyCommand`가 한다** (사람 조작과 AI 편집이 같은 길을 타야 하므로).
여기 있는 건 타입뿐이다 — 두 군데서 쓰인다:

1. `ai/`가 모델에게 출력 스키마로 준다. 강제하지 않으면 계속 깨진다.
2. `gen_schema.py`를 타고 `types.gen.ts`의 `Command`가 된다.

그래서 여기가 진실 공급원이고 TS 쪽은 생성물이다 (CLAUDE.md 2번).
op를 추가하면 `npm run gen:types` 후 `commands.ts`의 applyCommand에서 컴파일 에러가 난다.

AI 레이어가 떼어져 나가도(오픈코어) 이 파일은 코어에 남는다.
"""

from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field, RootModel

from schema import Node

# 파라미터 값. NODE_SPECS의 ParamSpec이 int 아니면 shape(list[int])이고,
# maxpool2d.stride만 None을 받는다. 스키마를 넓게 열면 모델이 엉뚱한 걸 넣는다.
ParamValue = Union[int, list[int], None]


class AddNode(BaseModel):
    op: Literal["add_node"]
    node: Node


class InsertNodes(BaseModel):
    """after 노드 뒤에 체인을 끼워 넣는다. "여기 conv 2개 넣어줘"가 이걸로 온다."""

    op: Literal["insert_nodes"]
    after: str
    nodes: list[Node]


class Connect(BaseModel):
    op: Literal["connect"]
    src: str
    dst: str


class Disconnect(BaseModel):
    op: Literal["disconnect"]
    src: str
    dst: str


class SetParam(BaseModel):
    op: Literal["set_param"]
    id: str
    key: str
    value: ParamValue


class MoveNode(BaseModel):
    """캔버스 좌표만 바꾼다. 사람이 드래그할 때 쓰는 것이고 AI는 쓸 일이 없다."""

    op: Literal["move_node"]
    id: str
    x: float
    y: float


class Delete(BaseModel):
    op: Literal["delete"]
    ids: list[str]


class Command(RootModel):
    """RootModel인 이유: json2ts가 이름 붙은 `Command` 타입으로 뽑으려면
    유니온이 $defs에 따로 서 있어야 한다. 인라인되면 TS에 이름이 안 남는다."""

    root: Annotated[
        Union[AddNode, InsertNodes, Connect, Disconnect, SetParam, MoveNode, Delete],
        Field(discriminator="op"),
    ]
