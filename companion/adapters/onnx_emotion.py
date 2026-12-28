"""Emotion analysis with a small local model (no network, no per-message cost).

Model: RoBERTa fine-tuned on GoEmotions, exported to ONNX and INT8-quantised (see
scripts/download_emotion_model.py). It scores 28 emotions independently ("multi-label"), so a message can
be sad AND nervous. onnxruntime runs it on the CPU in a few tens of milliseconds.
"""
import json
from pathlib import Path

import numpy as np

from ..domain.emotion import LABELS, summarize
from ..domain.types import EmotionResult

MAX_TOKENS = 128


class OnnxEmotionAnalyzer:
    def __init__(self, model_dir: str | Path):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        model_dir = Path(model_dir)
        config = json.loads((model_dir / "config.json").read_text())
        labels = tuple(config["id2label"][str(i)] for i in range(len(config["id2label"])))
        if labels != LABELS:        # the order of outputs must match our taxonomy, or every score is mislabelled
            raise ValueError("Model labels do not match companion.domain.emotion.LABELS")
        self._tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self._tokenizer.enable_truncation(max_length=MAX_TOKENS)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.log_severity_level = 3
        self._session = ort.InferenceSession(str(model_dir / "model_quantized.onnx"), options,
                                             providers=["CPUExecutionProvider"])

    @classmethod
    def load_if_present(cls, model_dir: str | Path) -> "OnnxEmotionAnalyzer | None":
        needed = ("model_quantized.onnx", "tokenizer.json", "config.json")
        if all((Path(model_dir) / name).exists() for name in needed):
            return cls(model_dir)
        return None

    def raw_scores(self, text: str) -> np.ndarray:
        encoded = self._tokenizer.encode(text or " ")
        feeds = {"input_ids": np.array([encoded.ids], dtype=np.int64),
                 "attention_mask": np.array([encoded.attention_mask], dtype=np.int64)}
        logits = self._session.run(None, feeds)[0][0]
        return 1.0 / (1.0 + np.exp(-logits))                  # sigmoid: each label is its own yes/no

    def analyze(self, text: str) -> EmotionResult:
        probabilities = self.raw_scores(text)
        return summarize({label: float(p) for label, p in zip(LABELS, probabilities)})
