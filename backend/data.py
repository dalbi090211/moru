"""경로 판별과 지연 로딩. 원본 데이터는 sidecar에서만 읽는다."""
import csv
import math
from pathlib import Path

import torch
from PIL import Image
from torch.utils.data import DataLoader, Dataset, random_split
from torchvision import datasets, transforms

from schema import DatasetNode


class CSVData(Dataset):
    """헤더 필수, 마지막 열은 클래스. 행 위치만 보관하고 값은 배치마다 읽는다."""

    def __init__(self, path):
        self.path = Path(path)
        self.offsets = []
        labels = set()
        with self.path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(iter(f.readline, ""))
            header = next(reader, [])
            if len(header) < 2 or len(set(header)) != len(header) or any(not h.strip() for h in header):
                raise ValueError("CSV는 고유한 헤더와 입력 열 + 마지막 정답 열이 필요하다.")
            self.features = len(header) - 1
            while True:
                offset = f.tell()
                row = next(reader, None)
                if row is None:
                    break
                if not row:
                    continue
                if len(row) != len(header) or not row[-1].strip():
                    raise ValueError(f"CSV {len(self.offsets) + 2}행: 열 수 또는 정답이 잘못됐다.")
                try:
                    values = [float(v) for v in row[:-1]]
                    if not all(math.isfinite(v) and abs(v) <= torch.finfo(torch.float32).max for v in values):
                        raise ValueError()
                except ValueError:
                    raise ValueError(f"CSV {len(self.offsets) + 2}행: 입력은 유한한 숫자여야 한다.") from None
                self.offsets.append(offset)
                labels.add(row[-1])
        self.labels = {label: i for i, label in enumerate(sorted(labels))}
        if len(self.offsets) < 2 or len(labels) < 2:
            raise ValueError("데이터는 최소 2개 샘플과 2개 클래스가 필요하다.")

    def __len__(self):
        return len(self.offsets)

    def __getitem__(self, index):
        with self.path.open(encoding="utf-8-sig", newline="") as f:
            f.seek(self.offsets[index])
            row = next(csv.reader(f))
        return torch.tensor([float(v) for v in row[:-1]]), self.labels[row[-1]]


def inspect_dataset(path: str) -> DatasetNode:
    source = Path(path).expanduser().resolve(strict=True)
    if source.is_file() and source.suffix.lower() == ".csv":
        try:
            data = CSVData(source)
        except csv.Error as e:
            raise ValueError(f"CSV 형식 오류: {e}") from e
        kind, shape, classes = "csv", [data.features], len(data.labels)
    elif source.is_dir():
        data = datasets.ImageFolder(source)
        if len(data) < 2 or len(data.classes) < 2:
            raise ValueError("이미지 폴더는 최소 2개 샘플과 2개 클래스 하위 폴더가 필요하다.")
        with Image.open(data.samples[0][0]) as image:
            shape = [3, image.height, image.width]
        kind, classes = "imagefolder", len(data.classes)
    else:
        raise ValueError("CSV 파일 또는 클래스별 하위 폴더가 있는 이미지 폴더를 놓아주세요.")
    return DatasetNode(id="dataset", type="dataset", path=str(source), kind=kind, shape=shape, classes=classes)


def load_dataset(node: DatasetNode, batch_size: int):
    if node.kind == "csv":
        data = CSVData(node.path)
    else:
        # 크기가 다른 이미지도 첫 이미지 크기에 맞춰 같은 배치에 담는다.
        data = datasets.ImageFolder(node.path, transform=transforms.Compose([
            transforms.Resize(tuple(node.shape[1:])), transforms.ToTensor(),
        ]))
    test_size = max(1, len(data) // 5)
    training, testing = random_split(data, [len(data) - test_size, test_size], generator=torch.Generator().manual_seed(0))
    return DataLoader(training, batch_size=batch_size, shuffle=True), DataLoader(testing, batch_size=512)
