"""pydantic 스키마 -> JSON Schema 덤프. npm run gen:types가 이걸 부른다.

여기서 나온 JSON을 json-schema-to-typescript가 frontend/src/types.gen.ts로 바꾼다.
타입을 손으로 두 번 쓰지 않기 위한 파이프의 앞쪽 절반이다.
"""

import json
from pathlib import Path

from pydantic import BaseModel

from schema import Command, Graph

OUT = Path(__file__).resolve().parent.parent / "frontend" / ".types.schema.json"


class GenTypes(BaseModel):
    """gen:types 입구. 여기 필드로 올린 모델만 types.gen.ts에 나온다.

    json2ts는 파일 하나만 먹으므로 내보낼 것을 한 모델에 모은다. 필드 이름이
    TS에서 인덱스 키가 된다 (commands.ts의 `GenTypes["command"]`).
    """

    graph: Graph
    command: Command


if __name__ == "__main__":
    schema = GenTypes.model_json_schema()
    # 필드마다 붙는 title은 json2ts가 타입 별칭(Id1, Type2...)으로 뱉어서 지운다.
    for obj in [schema, *schema.get("$defs", {}).values()]:
        for prop in obj.get("properties", {}).values():
            prop.pop("title", None)
    OUT.write_text(json.dumps(schema, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT}")
