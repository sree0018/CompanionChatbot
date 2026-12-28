"""One-off converter: Keras .h5 model + pickles  ->  TensorFlow-free files.

Why this exists
---------------
The chatbot's intent classifier is a small feed-forward network. Running it with
TensorFlow means a ~1.5 GB install and ~500 MB of RAM at import time, which does
not fit on a small/cheap cloud server. The maths of a Dense network is just matrix
multiplication, so we export the weights once and run them with numpy instead.

Pickle files can execute arbitrary code when loaded, so we also convert the word
list and class list to plain JSON.

Usage (only needed if you ever retrain the model):
    pip install h5py
    python scripts/export_model.py chatbot_model.h5 words.pkl classes.pkl data/
"""
import json
import pickle
import sys
from pathlib import Path

import h5py
import numpy as np


def main(h5_path: str, words_pkl: str, classes_pkl: str, out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    with h5py.File(h5_path, "r") as f:
        config = json.loads(f.attrs["model_config"])
        dense_layers = [
            layer["config"]
            for layer in config["config"]["layers"]
            if layer["class_name"] == "Dense"
        ]
        arrays = {}
        activations = []
        for i, cfg in enumerate(dense_layers):
            name = cfg["name"]
            arrays[f"w{i}"] = np.array(f["model_weights"][name][name]["kernel:0"], dtype=np.float32)
            arrays[f"b{i}"] = np.array(f["model_weights"][name][name]["bias:0"], dtype=np.float32)
            activations.append(cfg["activation"])

    # Dropout layers are only active during training, so they are skipped here.
    assert all(a == "relu" for a in activations[:-1]) and activations[-1] == "softmax", activations
    np.savez_compressed(out / "model_weights.npz", **arrays)

    # Plain pickles of lists of strings -> JSON. Only run this on files you trust.
    words = pickle.load(open(words_pkl, "rb"))
    classes = pickle.load(open(classes_pkl, "rb"))
    (out / "words.json").write_text(json.dumps(words, ensure_ascii=False))
    (out / "classes.json").write_text(json.dumps(classes, ensure_ascii=False))
    print(f"Exported {len(dense_layers)} dense layers, {len(words)} words, {len(classes)} classes -> {out}/")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
