#!/usr/bin/env python3
"""
Join the frames written by render_stacked_composite.js into one animated PNG.

The animation plays once and stays on the finished keymap. Programs that can't play
animated PNGs show the finished keymap.

Usage:
    python3 scripts/assemble_keymap_animation.py FRAMES_DIR OUTPUT
"""
import argparse
from math import ceil
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

FRAME_MS = 50  # keep equal to FRAME_MS in keymap_animation.js
CORNER_RADIUS = 44
CORNER_SHADES = 16
ART_COLORS = 256 - CORNER_SHADES


def load_frames(folder: Path):
    """Return the distinct frames and how long each is shown."""
    frames, durations = [], []
    for path in sorted(folder.glob("*.png")):
        with Image.open(path) as picture:
            frame = picture.convert("RGB")
        if frames and ImageChops.difference(frames[-1], frame).getbbox() is None:
            durations[-1] += FRAME_MS
        else:
            frames.append(frame)
            durations.append(FRAME_MS)
    if len(frames) < 2:
        raise SystemExit(f"No animation frames found in {folder}")
    return frames, durations


def build_palette(frames, solids):
    """Choose one set of colors for all frames, so the text doesn't flicker."""
    width, height = frames[-1].size
    samples = [f.resize((width // 3, height // 3), Image.Resampling.NEAREST) for f in frames[::6]]
    counts = {}
    for sample in [*samples, frames[-1]]:
        for count, color in sample.getcolors(sample.width * sample.height):
            counts[color] = counts.get(color, 0) + count
    # Large flat areas would otherwise take the colors that small text needs.
    pixels = [color for color, count in counts.items() for _ in range(min(ceil(count**0.5), 60))]
    swatch = Image.new("RGB", (len(pixels), 1))
    swatch.putdata(pixels)
    shades = swatch.quantize(ART_COLORS - len(solids), Image.Quantize.MEDIANCUT).getpalette()
    palette = Image.new("P", (1, 1))
    palette.putpalette([value for color in solids for value in color] + shades[: (ART_COLORS - len(solids)) * 3])
    return palette


def solid_colors(frame):
    """The most common colors, such as keys and text, which must come out exact."""
    smallest = frame.width * frame.height // 5000
    counts = sorted(frame.getcolors(frame.width * frame.height), reverse=True)
    return [color for count, color in counts[: ART_COLORS // 4] if count >= smallest]


def corner_mask(size):
    """Opacity of the rounded picture, with smooth edges."""
    scale = 4
    big = Image.new("L", (size[0] * scale, size[1] * scale), 0)
    ImageDraw.Draw(big).rounded_rectangle(
        (0, 0, big.width - 1, big.height - 1), CORNER_RADIUS * scale, fill=255
    )
    return big.resize(size, Image.Resampling.LANCZOS)


def assemble(folder: Path, output: Path):
    frames, durations = load_frames(folder)
    flat = frames[0].getpixel((frames[0].width // 2, 0))
    solids = solid_colors(frames[-1])
    palette = build_palette(frames, solids)

    # The last palette entries are the background at rising opacity, for the corners.
    opacities = [round(255 * step / CORNER_SHADES) for step in range(CORNER_SHADES)]
    mask = corner_mask(frames[0].size)
    corners = mask.point(lambda a: 255 if a < 248 else 0)
    shades = mask.point(lambda a: ART_COLORS + min(CORNER_SHADES - 1, round(a * CORNER_SHADES / 255)))

    indexed = []
    for frame in frames:
        frame = frame.quantize(palette=palette, dither=Image.Dither.NONE)
        frame.paste(shades, mask=corners)
        colors = frame.getpalette()[: ART_COLORS * 3]
        colors += [0] * (ART_COLORS * 3 - len(colors))
        # Shades within a hair of a flat color become exactly that color.
        for i in range(0, len(colors), 3):
            off = {s: max(abs(a - b) for a, b in zip(colors[i : i + 3], s)) for s in solids}
            nearest = min(off, key=off.get)
            if off[nearest] <= 6:
                colors[i : i + 3] = nearest
        frame.putpalette(colors + list(flat) * CORNER_SHADES)
        indexed.append(frame)

    indexed[-1].save(
        output,
        format="PNG",
        save_all=True,
        default_image=True,
        append_images=indexed,
        duration=durations,
        loop=1,
        disposal=0,
        blend=0,
        transparency=bytes([255] * ART_COLORS + opacities),
        optimize=True,
    )
    print(f"Wrote {output}: {len(frames)} frames, {output.stat().st_size / 1e6:.2f} MB")


def main():
    parser = argparse.ArgumentParser(description="Join keymap frames into an animated PNG.")
    parser.add_argument("frames", type=Path, help="folder of numbered PNG frames")
    parser.add_argument("output", type=Path, help="animated PNG to write")
    args = parser.parse_args()
    assemble(args.frames, args.output)


if __name__ == "__main__":
    main()
