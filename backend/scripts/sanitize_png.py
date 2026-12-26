"""Flatten local redacted bill PNG/JPEG images into clean RGB PNGs that pass verify_png().

Usage (from backend/):
  uv run python -m scripts.sanitize_png path/to/redacted_bill.png fixtures/raw/benchmark/A.png
"""

from __future__ import annotations

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from scripts.privacy_preflight import verify_png


def sanitize_to_strict_rgb_png(src: Path, dst: Path) -> str:
    """Re-encode an already visually redacted raster as a clean RGB PNG with no metadata chunks."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as img:
        if img.width * img.height > 16_000_000:
            raise ValueError("Image exceeds the benchmark pixel limit.")
        # Discard metadata and composite onto white so hidden RGB cannot reappear.
        rgba = img.convert("RGBA")
        clean = Image.new("RGB", img.size, "white")
        clean.paste(rgba, mask=rgba.getchannel("A"))
    with TemporaryDirectory(dir=dst.parent) as folder:
        candidate = Path(folder) / "candidate.png"
        clean.save(candidate, format="PNG")
        digest = verify_png(candidate)
        with dst.open("xb") as output:
            output.write(candidate.read_bytes())
    return digest


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        raise SystemExit("Usage: uv run python -m scripts.sanitize_png <input_image> <output_png>")
    digest = sanitize_to_strict_rgb_png(Path(args[0]), Path(args[1]))
    print(f"OK: {args[1]} | sha256={digest}")


if __name__ == "__main__":
    main()
