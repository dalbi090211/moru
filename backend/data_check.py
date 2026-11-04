"""임시 데이터만 사용: 판별, 지연 로딩, shape 검증, 실제 학습까지."""
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from data import CSVData, inspect_dataset, load_dataset
from schema import Graph
from train import train
from compile import GraphError, build_training, compile_graph


def check():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        csv = root / "table.csv"
        csv.write_text('a,b,label\n1,2,no\n2,3,yes\n3,4,no\n4,5,yes\n', encoding="utf-8")
        node = inspect_dataset(str(csv))
        assert node.kind == "csv" and node.shape == [2] and node.classes == 2
        assert len(CSVData(csv)) == 4
        images = root / "images"
        for label in ("cat", "dog"):
            (images / label).mkdir(parents=True)
            for i in range(3):
                Image.new("RGB", (8 + i, 8 + i)).save(images / label / f"{i}.png")
        image_node = inspect_dataset(str(images))
        assert image_node.shape == [3, 8, 8]
        for source in (node, image_node):
            a, b = load_dataset(source, 2)
            assert len(a.dataset) + len(b.dataset) == (4 if source.kind == "csv" else 6)
            x, y = next(iter(a))
            assert list(x.shape[1:]) == source.shape
            nodes = [source.model_dump()]
            edges = []
            previous = source.id
            if source.kind == "imagefolder":
                nodes.append(dict(id="flat", type="flatten"))
                edges.append(dict(src=previous, dst="flat"))
                previous = "flat"
            nodes.append(dict(id="out", type="linear", out_features=2))
            edges.append(dict(src=previous, dst="out"))
            graph = Graph.model_validate(dict(nodes=nodes, edges=edges, train=dict(batch_size=2)))
            events = []
            train(graph, events.append)
            assert any("loss" in e for e in events) and any("acc" in e for e in events)
            graph.node("out").out_features = 3
            try:
                model, shapes = compile_graph(graph)
                build_training(graph, model, shapes)
            except GraphError:
                pass
            else:
                raise AssertionError("잘못된 출력 클래스 수가 통과했다")
        for text in ('a,b,label\n1,nan,x\n2,3,y\n', 'a,label\n1,x\n2,x\n', 'a,label\n1,x,extra\n2,y\n'):
            csv.write_text(text, encoding="utf-8")
            try:
                inspect_dataset(str(csv))
            except ValueError:
                pass
            else:
                raise AssertionError("잘못된 CSV가 통과했다")
        # 인용된 줄바꿈도 행 위치와 지연 로딩이 일치해야 한다.
        csv.write_text('a,label\n1,"class\na"\n2,b\n', encoding="utf-8")
        data = CSVData(csv)
        assert data[0][1] != data[1][1]
    print("dataset checks passed")


if __name__ == "__main__":
    check()
