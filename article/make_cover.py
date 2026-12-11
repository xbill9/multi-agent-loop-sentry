"""Textless cover: four agent nodes joined by one trace, with a span waterfall under it.

Draws at 2x, downsamples, and writes the dev.to (1376x578) and Builder Center
(1200x675) sizes named by a hash of their bytes.
"""

import hashlib
import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SURFACE = (14, 20, 38)
PAPER = (232, 236, 245)
BLUE = (88, 140, 255)
ORANGE = (255, 146, 64)
MUTED = (60, 72, 104)
PINK = (236, 96, 160)


def draw(w, h):
    s = 2
    W, H = w * s, h * s
    img = Image.new("RGB", (W, H), SURFACE)
    glow = Image.new("RGB", (W, H), SURFACE)
    g = ImageDraw.Draw(glow)
    d = ImageDraw.Draw(img)

    cy = int(H * 0.34)
    xs = [int(W * f) for f in (0.16, 0.39, 0.61, 0.84)]
    r = int(H * 0.085)

    # the trace thread
    g.line([(xs[0], cy), (xs[-1], cy)], fill=ORANGE, width=int(H * 0.03))
    glow = glow.filter(ImageFilter.GaussianBlur(H * 0.02))
    img = Image.blend(img, glow, 0.9)
    d = ImageDraw.Draw(img)
    d.line([(xs[0], cy), (xs[-1], cy)], fill=ORANGE, width=int(H * 0.012))

    # agent nodes: a rounded head with two eyes
    for i, x in enumerate(xs):
        col = BLUE if i else PINK
        d.rounded_rectangle([x - r, cy - r, x + r, cy + r], radius=int(r * 0.45), fill=col)
        e = int(r * 0.16)
        for ex in (x - int(r * 0.38), x + int(r * 0.38)):
            d.ellipse([ex - e, cy - int(r * 0.15) - e, ex + e, cy - int(r * 0.15) + e], fill=SURFACE)
        d.rounded_rectangle([x - int(r * 0.4), cy + int(r * 0.3), x + int(r * 0.4), cy + int(r * 0.42)],
                            radius=int(r * 0.06), fill=SURFACE)
        d.line([(x, cy - r), (x, cy - int(r * 1.45))], fill=col, width=int(r * 0.12))
        d.ellipse([x - int(r * 0.16), cy - int(r * 1.6), x + int(r * 0.16), cy - int(r * 1.28)], fill=ORANGE)

    # span waterfall under the thread
    left, right = int(W * 0.1), int(W * 0.9)
    span = right - left
    bars = [
        (0.00, 1.00, MUTED), (0.02, 0.96, PINK), (0.03, 0.30, BLUE), (0.05, 0.27, ORANGE),
        (0.32, 0.52, BLUE), (0.34, 0.50, ORANGE), (0.54, 0.62, BLUE), (0.64, 0.95, BLUE),
        (0.66, 0.93, ORANGE),
    ]
    top = int(H * 0.56)
    bh = int(H * 0.028)
    gap = int(H * 0.012)
    for i, (a, b, col) in enumerate(bars):
        y = top + i * (bh + gap)
        d.rounded_rectangle([left + int(span * a), y, left + int(span * b), y + bh], radius=bh // 2, fill=col)
    for x in xs:
        d.line([(x, cy + r), (x, top - gap)], fill=MUTED, width=int(H * 0.004))
    return img.resize((w, h), Image.LANCZOS)


def save(img, out_dir, stem):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    data = buf.getvalue()
    name = f"{stem}.{hashlib.sha256(data).hexdigest()[:8]}.jpg"
    (out_dir / name).write_bytes(data)
    print(f"wrote {name}  {img.size[0]}x{img.size[1]}  {len(data) // 1024} KB")


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    save(draw(1376, 578), out, "devto-cover")
    save(draw(1200, 675), out, "builder-cover")
