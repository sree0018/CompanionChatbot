"""Download the emotion model into data/emotion/ (run once; the Dockerfile runs it at build time).

The model is SamLowe/roberta-base-go_emotions-onnx (MIT licence): RoBERTa fine-tuned on Google's GoEmotions
dataset, 28 labels, INT8-quantised (125 MB) so it runs on a small CPU server.

Supply-chain care (OWASP LLM03): we pin an exact repository revision, so the URL can never silently serve
different files, and we check the SHA-256 of the model file after downloading.
Nothing about any user is sent anywhere: this only downloads public files.
"""
import hashlib
import ssl
import sys
import urllib.request
from pathlib import Path

REPO = "SamLowe/roberta-base-go_emotions-onnx"
REVISION = "90ee0c1c4796d370e68968687b8ba51fc11224f4"
FILES = {                      # remote path -> expected SHA-256 (None = covered by the pinned revision)
    "onnx/model_quantized.onnx": "0c1981c5b479674747911c8e2228f0c4ec90bf47bf66e830f7d4fc62be082958",
    "onnx/tokenizer.json": None,
    "onnx/config.json": None,
}
DEST = Path(__file__).resolve().parent.parent / "data" / "emotion"


def tls_context() -> ssl.SSLContext:
    """Use certifi's CA bundle when available (python.org builds on macOS ship without root certificates)."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    for remote, expected in FILES.items():
        target = DEST / Path(remote).name
        if target.exists() and (expected is None or sha256(target) == expected):
            print(f"ok       {target.name} (already present)")
            continue
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{remote}"
        print(f"download {target.name} ...", flush=True)
        partial = target.with_suffix(target.suffix + ".part")
        with urllib.request.urlopen(url, timeout=120, context=tls_context()) as response, partial.open("wb") as out:
            while block := response.read(1 << 20):
                out.write(block)
        if expected and sha256(partial) != expected:
            partial.unlink()
            print(f"CHECKSUM MISMATCH for {remote}: refusing to use it", file=sys.stderr)
            return 1
        partial.replace(target)
    print(f"Done. Model files are in {DEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
