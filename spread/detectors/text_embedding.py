"""Sentence embeddings for keyword stuffing: the official ONNX export of intfloat/multilingual-e5-base
(Wang et al., arXiv:2402.05672; MIT license; revision d128750597153bb5987e10b1c3493a34e5a4502a), placed in
reference/models/multilingual-e5-base/ (model.onnx, tokenizer.json). Queries are prefixed with "query: ", passages
with "passage: "; mean pooling over the attention mask, L2-normalized. Runs on CPU with onnxruntime.
"""

import os
import threading
from pathlib import Path
from typing import List, Optional

import numpy as np

MODEL_DIR = Path(__file__).resolve().parents[2] / 'reference' / 'models' / 'multilingual-e5-base'


class Embedder:
    _instances: dict = {}
    _lock = threading.Lock()

    def __init__(self, model_dir: Path = MODEL_DIR, threads: int = 0):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads or int(os.environ.get('KS_EMBED_THREADS', '8'))
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.session = ort.InferenceSession(str(model_dir / 'model.onnx'), opts, providers=['CPUExecutionProvider'])
        self.inputs = {i.name for i in self.session.get_inputs()}
        self.tokenizer = Tokenizer.from_file(str(model_dir / 'tokenizer.json'))

    @classmethod
    def get(cls, model_dir: Path = MODEL_DIR) -> 'Embedder':
        """One instance per model directory."""
        with cls._lock:
            key = str(model_dir)
            if key not in cls._instances:
                cls._instances[key] = cls(Path(model_dir))
            return cls._instances[key]

    def encode(self, texts: List[str], prefix: str, max_length: int = 256, batch: int = 32) -> np.ndarray:
        """-> L2-normalized vectors of shape (len(texts), dim)"""
        out = []
        for i in range(0, len(texts), batch):
            chunk = [prefix + t for t in texts[i:i + batch]]
            self.tokenizer.enable_truncation(max_length=max_length)
            self.tokenizer.enable_padding()
            enc = self.tokenizer.encode_batch(chunk)
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feeds = {'input_ids': ids, 'attention_mask': mask}
            if 'token_type_ids' in self.inputs:
                feeds['token_type_ids'] = np.zeros_like(ids)
            hidden = self.session.run(None, feeds)[0]                       # (b, seq, 768)
            m = mask[..., None].astype(np.float32)
            vec = (hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)
            out.append(vec / np.clip(np.linalg.norm(vec, axis=1, keepdims=True), 1e-12, None))
        return np.vstack(out) if out else np.zeros((0, 768), dtype=np.float32)

    def queries(self, texts: List[str]) -> np.ndarray:
        return self.encode(texts, 'query: ', max_length=32)

    def passages(self, texts: List[str]) -> np.ndarray:
        return self.encode(texts, 'passage: ', max_length=256)
