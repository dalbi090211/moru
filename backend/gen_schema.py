"""pydantic 스키마 -> JSON Schema 덤프. npm run gen:types가 이걸 부른다.

여기서 나온 JSON을 json-schema-to-typescript가 frontend/src/types.gen.ts로 바꾼다.
타입을 손으로 두 번 쓰지 않기 위한 파이프의 앞쪽 절반이다.
"""

import json
from pathlib import Path

from pydantic import BaseModel

from commands import Command
from schema import Graph

OUT = Path(__file__).resolve().parent.parent / "frontend" / ".graph.schema.json"


class Root(BaseModel):
    """gen:types 전용 껍데기. Graph와 Command를 한 파일로 뽑으려고 있다.

    json2ts는 입력 하나당 파일 하나를 뱉으므로, 둘을 $defs에 같이 세우려면
    둘 다 참조하는 루트가 필요하다. types.gen.ts에 남는 `Root` 인터페이스는
    아무도 안 쓰는 부산물이다.
    """

    graph: Graph
    command: Command


if __name__ == "__main__":
    schema = Root.model_json_schema()
    schema["title"] = "Root"
    # 필드마다 붙는 title은 json2ts가 타입 별칭(Id1, Type2...)으로 뱉어서 지운다.
    for obj in [schema, *schema.get("$defs", {}).values()]:
        for prop in obj.get("properties", {}).values():
            prop.pop("title", None)
    OUT.write_text(json.dumps(schema, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT}")
