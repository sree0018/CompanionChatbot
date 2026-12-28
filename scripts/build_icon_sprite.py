"""Build static/icons.svg: one small sprite containing only the Lucide icons the UI uses.

Lucide (https://lucide.dev, ISC licence) is vendored, not loaded from a CDN, because our content-security
policy only allows files from our own server. To add an icon: add its name below and re-run
    python scripts/build_icon_sprite.py <path to lucide-static's icons/ folder>
(get it with: npm pack lucide-static; tar -xzf lucide-static-*.tgz; the folder is package/icons).
"""
import re
import sys
from pathlib import Path

ICONS = ["life-buoy", "ellipsis", "send", "x", "eye", "eye-off", "moon", "sun", "wind", "book-open", "heart-handshake",
         "shield-check", "log-out", "chart-line", "trash-2", "message-circle", "heart", "bed-double", "check", "info",
         "leaf", "sparkles", "panel-right-open"]
OUT = Path(__file__).resolve().parent.parent / "static" / "icons.svg"


def main(folder: str) -> None:
    symbols = []
    for name in ICONS:
        svg = (Path(folder) / f"{name}.svg").read_text()
        inner = re.search(r"<svg[^>]*>(.*)</svg>", svg, re.S).group(1)
        inner = re.sub(r"\s+", " ", inner).strip()
        symbols.append(f'<symbol id="{name}" viewBox="0 0 24 24">{inner}</symbol>')
    OUT.write_text('<svg xmlns="http://www.w3.org/2000/svg">\n' + "\n".join(symbols) + "\n</svg>\n")
    print(f"Wrote {OUT} ({OUT.stat().st_size} bytes, {len(ICONS)} icons)")


if __name__ == "__main__":
    main(sys.argv[1])
