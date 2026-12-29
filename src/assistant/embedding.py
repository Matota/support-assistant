"""Turns text into vectors on this machine. Nothing is sent to anybody."""

import hashlib
import io
import os
import tarfile
import urllib.request
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from tokenizers import Tokenizer, Truncation

# ONNX Runtime reports its use to Microsoft unless this is set before it loads.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
import onnxruntime  # noqa: E402

# all-MiniLM-L6-v2: Apache-2.0, 90 MB, and quick enough without a GPU.
MODEL_URL = "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz"
MODEL_SHA256 = "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3"
MAX_TOKENS = 128  # the length the model was trained on; it accepts 256, but finds less


def download_model(folder: Path) -> None:
    if (folder / "model.onnx").exists():
        return
    with urllib.request.urlopen(MODEL_URL, timeout=120) as response:  # noqa: S310 - a fixed https address
        data = response.read()
    if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise RuntimeError("the downloaded model is not the expected one")
    folder.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        # The model goes last, because its presence means that all is there.
        for name in ("tokenizer.json", "model.onnx"):
            content = archive.extractfile(f"onnx/{name}")
            if content is None:
                raise RuntimeError(f"{name} is missing from the model")
            (folder / name).write_bytes(content.read())


class Embedder:
    def __init__(self, folder: Path) -> None:
        tokenizer = Tokenizer.from_file(folder / "tokenizer.json")
        tokenizer.padding = None
        tokenizer.truncation = None
        self._tokenizer = tokenizer.compile()
        self._session = onnxruntime.InferenceSession(str(folder / "model.onnx"), providers=["CPUExecutionProvider"])

    def count_tokens(self, text: str) -> int:
        return len(self._tokenizer.encode(text).ids)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), 32):
            vectors += self._embed_batch(texts[start : start + 32])
        return vectors

    def _embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        batch = self._tokenizer.encode_batch(list(texts), truncation=Truncation(max_length=MAX_TOKENS))
        encoded = [encoding.ids for encoding in batch]
        ids = np.zeros((len(encoded), max(map(len, encoded))), dtype=np.int64)
        mask = np.zeros_like(ids)
        for row, tokens in enumerate(encoded):
            ids[row, : len(tokens)] = tokens
            mask[row, : len(tokens)] = 1
        states = self._session.run(
            None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        )[0]
        # The average of all real tokens, scaled to length 1.
        weights = mask[:, :, None].astype(np.float32)
        mean = (states * weights).sum(axis=1) / weights.sum(axis=1)
        vectors: list[list[float]] = (mean / np.linalg.norm(mean, axis=1, keepdims=True)).tolist()
        return vectors
