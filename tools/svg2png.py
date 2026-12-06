"""Tiny rasterizer for KiCad-exported SVGs (paths made of M/L, rects, circles) -> PNG.
Usage: python svg2png.py in.svg out.png [px_per_mm] [x0 y0 x1 y1 crop in mm]
"""
import re
import struct
import sys
import zlib

import numpy as np


def _color(style, key):
    m = re.search(key + r":\s*(#[0-9A-Fa-f]{6}|none)", style)
    if not m or m.group(1) == "none":
        return None
    h = m.group(1)
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def _width(style):
    m = re.search(r"stroke-width:\s*([0-9.]+)", style)
    return float(m.group(1)) if m else 0.15


def write_png(path, img):
    h, w, _ = img.shape
    raw = b"".join(b"\x00" + img[y].tobytes() for y in range(h))

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def render(svg_text, scale=4.0, crop=None):
    vb = re.search(r'viewBox="([0-9.\-]+) ([0-9.\-]+) ([0-9.\-]+) ([0-9.\-]+)"', svg_text)
    W, H = float(vb.group(3)), float(vb.group(4))
    x0, y0, x1, y1 = crop if crop else (0, 0, W, H)
    w, h = int((x1 - x0) * scale), int((y1 - y0) * scale)
    img = np.full((h, w, 3), 255, np.uint8)

    def line(ax, ay, bx, by, col, wd):
        ax, ay, bx, by = (ax - x0) * scale, (ay - y0) * scale, (bx - x0) * scale, (by - y0) * scale
        n = int(max(abs(bx - ax), abs(by - ay)) * 1.5) + 2
        xs = np.linspace(ax, bx, n)
        ys = np.linspace(ay, by, n)
        r = max(0, int(wd * scale / 2))
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                xi = (xs + dx).astype(int)
                yi = (ys + dy).astype(int)
                ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h)
                img[yi[ok], xi[ok]] = col

    pos = 0
    style_stack = []
    for m in re.finditer(r'<g(?: style="([^"]*)")?[^>]*>|</g>|<path (?:style="([^"]*)"\s*)?d="([^"]*)"|<rect ([^>]*)/>|'
                         r'<circle ([^>]*)/>', svg_text, re.S):
        if m.group(0).startswith("<g"):
            # every <g> is pushed (unstyled ones inherit) so that each </g> pops the right entry
            style_stack.append(m.group(1) if m.group(1) is not None else (style_stack[-1] if style_stack else ""))
            continue
        if m.group(0) == "</g>":
            if style_stack:
                style_stack.pop()
            continue
        st = style_stack[-1] if style_stack else ""
        if m.group(2):
            st = m.group(2)
        col = _color(st, "stroke") or (0, 0, 0)
        if col == (0xF5, 0xF4, 0xEF):
            continue
        wd = _width(st)
        if m.group(3) is not None:
            d = m.group(3)
            # tokens: commands and numbers; pairs after M are implicit line-tos (KiCad polylines)
            toks = re.findall(r"[MLAZmlaz]|-?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?", d)
            px = py = sx = sy = None
            cmd = None
            k = 0
            while k < len(toks):
                tk = toks[k]
                if tk.isalpha():
                    cmd = tk.upper()
                    k += 1
                    if cmd == "Z" and sx is not None and px is not None:
                        line(px, py, sx, sy, col, wd)
                        px, py = sx, sy
                    continue
                if cmd == "A":          # rx ry rot large sweep x y -> chord approximation
                    vals = toks[k:k + 7]
                    k += 7
                    if len(vals) == 7 and px is not None:
                        a, b = float(vals[5]), float(vals[6])
                        line(px, py, a, b, col, wd)
                        px, py = a, b
                    continue
                if k + 1 >= len(toks):
                    break
                a, b = float(toks[k]), float(toks[k + 1])
                k += 2
                if cmd == "M":
                    sx, sy = a, b
                    px, py = a, b
                    cmd = "L"
                else:
                    if px is not None:
                        line(px, py, a, b, col, wd)
                    px, py = a, b
        elif m.group(5) is not None:
            a = dict(re.findall(r'(\w+)="([0-9.\-]+)"', m.group(5)))
            cx, cy, r = float(a.get("cx", 0)), float(a.get("cy", 0)), float(a.get("r", 0))
            fill = _color(st, "fill")
            if fill and "fill:none" not in st.replace(" ", ""):
                yy, xx = np.ogrid[:h, :w]
                mask = ((xx - (cx - x0) * scale) ** 2 + (yy - (cy - y0) * scale) ** 2) <= (r * scale) ** 2
                img[mask] = fill
            else:
                t = np.linspace(0, 2 * np.pi, 24)
                for k in range(23):
                    line(cx + r * np.cos(t[k]), cy + r * np.sin(t[k]), cx + r * np.cos(t[k + 1]),
                         cy + r * np.sin(t[k + 1]), col, wd)
        elif m.group(4) is not None:
            a = dict(re.findall(r'(\w+)="([0-9.\-]+)"', m.group(4)))
            rx, ry, rw, rh = (float(a.get(k, 0)) for k in ("x", "y", "width", "height"))
            if rw >= W * 0.99:
                continue
            for (ax, ay, bx, by) in ((rx, ry, rx + rw, ry), (rx + rw, ry, rx + rw, ry + rh),
                                     (rx + rw, ry + rh, rx, ry + rh), (rx, ry + rh, rx, ry)):
                line(ax, ay, bx, by, col, wd)
    return img


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    scale = float(sys.argv[3]) if len(sys.argv) > 3 else 4.0
    crop = tuple(float(v) for v in sys.argv[4:8]) if len(sys.argv) >= 8 else None
    with open(src, encoding="utf-8") as f:
        img = render(f.read(), scale, crop)
    write_png(dst, img)
    print("wrote", dst, img.shape)
