"""240x240 full-screen usage card (Photo mode / Photo Album theme).

Pure black, flat colours. The 5h window fills the top half with a
header line ("5h  resets 19:40   updated 14:55") over a percentage as
large as the width allows. The 7d window fills the bottom half the same
way.

Optionally a looping GIF (``gif_path``) sits in the bottom-right corner.
Then the 7d number shares the bottom half with it, and the output is an
animated GIF with the numbers baked into every frame instead of a JPEG.
The Ultra's photo album plays animated GIFs.

Flat colours only: gradients and near-black panels band visibly once
compressed. Static layers are drawn at 3x and downsampled so glyph edges
are anti-aliased; JPEGs are saved without chroma subsampling so coloured
text keeps clean edges.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont, ImageSequence

from claude_meter.renderers import COLOR_GREEN, COLOR_RED, COLOR_YELLOW, load_font

DISPLAY_SIZE = (240, 240)
SS = 3                                   # supersample factor
MARGIN = 12
HALF_H = 120
PCT_MAX_PT = 96
PCT_MIN_PT = 36

GIF_SIZE   = 110                         # px, square, bottom-right
GIF_INSET  = 6
GIF_COLORS = 96

BG    = (0, 0, 0)
DIM   = (127, 132, 156)
LABEL = (180, 190, 254)

# Windows-first; load_font() supplies the cross-platform bold fallback.
SEMIBOLD  = ["C:/Windows/Fonts/seguisb.ttf"]
SEMILIGHT = ["C:/Windows/Fonts/segoeuisl.ttf"]


def tone(pct: float):
    if pct >= 90:
        return COLOR_RED
    if pct >= 70:
        return COLOR_YELLOW
    return COLOR_GREEN


def _font(candidates: list[str], size: int) -> ImageFont.ImageFont:
    for path in candidates:
        try:
            return ImageFont.truetype(path, size * SS)
        except OSError:
            continue
    return load_font(size * SS)


@dataclass
class _Clip:
    frames: list[Image.Image]            # RGB, GIF_SIZE x GIF_SIZE
    durations: list[int]                 # ms


def load_clip(path: str, size: int = GIF_SIZE) -> _Clip:
    """Centre-crop every frame of a GIF to a square and scale it to `size`."""
    src = Image.open(path)
    frames, durations = [], []
    for frame in ImageSequence.Iterator(src):
        rgb = frame.convert("RGB")
        w, h = rgb.size
        s = min(w, h)
        box = ((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s)
        frames.append(rgb.crop(box).resize((size, size), Image.LANCZOS))
        durations.append(int(frame.info.get("duration", 100)) or 100)
    return _Clip(frames, durations)


class Photo240Renderer:
    def __init__(self, gif_path: str = "") -> None:
        self._pct_fonts: dict[int, ImageFont.ImageFont] = {}
        # Decode once; the clip doesn't change between pushes.
        self._clip = load_clip(gif_path) if gif_path else None

    def render(self, five_pct: float, five_reset: str,
               week_pct: float, week_reset: str, *,
               updated: str = "") -> bytes:
        base = self._draw_static(five_pct, five_reset, week_pct, week_reset, updated)
        if self._clip is None:
            buf = io.BytesIO()
            base.save(buf, format="JPEG", quality=95, subsampling=0)
            return buf.getvalue()
        return self._animate(base)

    # -- static layer -------------------------------------------------------

    def _draw_static(self, five_pct: float, five_reset: str,
                     week_pct: float, week_reset: str, updated: str) -> Image.Image:
        size = DISPLAY_SIZE[0] * SS
        img  = Image.new("RGB", (size, size), BG)
        draw = ImageDraw.Draw(img)
        x0, x1 = MARGIN * SS, size - MARGIN * SS

        self._half(draw, 0, x0, x1, "5h", five_pct, f"resets {five_reset}",
                   f"updated {updated}" if updated else "")

        if self._clip is None:
            self._half(draw, HALF_H * SS, x0, x1, "7d", week_pct,
                       f"resets {week_reset}", "")
        else:
            # Left column beside the GIF: label, reset, then the number.
            gif_left = (DISPLAY_SIZE[0] - GIF_INSET - GIF_SIZE) * SS
            self._half_narrow(draw, HALF_H * SS, x0, gif_left - 8 * SS,
                              "7d", week_pct, week_reset)

        return img.resize(DISPLAY_SIZE, Image.LANCZOS)

    def _header(self, draw, y: int, x0: int, x1: int,
                label: str, note: str, right_note: str) -> None:
        f_label = _font(SEMIBOLD, 18)
        f_small = _font(SEMILIGHT, 14)
        _, lt, _, lb = draw.textbbox((0, 0), label, font=f_label)
        draw.text((x0, y - lt), label, font=f_label, fill=LABEL)
        lw = draw.textlength(label, font=f_label)
        _, _, _, sb = draw.textbbox((0, 0), "Ag", font=f_small)
        base_y = y - lt + lb                     # label baseline
        draw.text((x0 + lw + 8 * SS, base_y - sb), note, font=f_small, fill=DIM)
        if right_note:
            rw = draw.textlength(right_note, font=f_small)
            draw.text((x1 - rw, base_y - sb), right_note, font=f_small, fill=DIM)

    def _half(self, draw, top: int, x0: int, x1: int, label: str, pct: float,
              note: str, right_note: str) -> None:
        self._header(draw, top + 10 * SS, x0, x1, label, note, right_note)
        self._number(draw, x0, x1 - x0, top + 36 * SS, pct)

    def _half_narrow(self, draw, top: int, x0: int, x1: int,
                     label: str, pct: float, reset: str) -> None:
        f_label = _font(SEMIBOLD, 18)
        f_small = _font(SEMILIGHT, 13)
        _, lt, _, lb = draw.textbbox((0, 0), label, font=f_label)
        draw.text((x0, top + 10 * SS - lt), label, font=f_label, fill=LABEL)
        _, st, _, _ = draw.textbbox((0, 0), reset, font=f_small)
        draw.text((x0, top + 10 * SS - lt + lb + 4 * SS - st), f"resets {reset}",
                  font=f_small, fill=DIM)
        # Number sits at the bottom of the column, as large as fits.
        pct  = max(0.0, min(pct, 999.0))
        text = f"{pct:.0f}%"
        font = self._fit(draw, text, x1 - x0)
        l, t, _, b = draw.textbbox((0, 0), text, font=font)
        bottom = (HALF_H * 2 - GIF_INSET) * SS
        draw.text((x0 - l, bottom - b), text, font=font, fill=tone(pct))

    def _number(self, draw, x0: int, width: int, y_top: int, pct: float) -> None:
        pct  = max(0.0, min(pct, 999.0))
        text = f"{pct:.0f}%"
        font = self._fit(draw, text, width)
        l, t, _, _ = draw.textbbox((0, 0), text, font=font)
        draw.text((x0 - l, y_top - t), text, font=font, fill=tone(pct))

    def _fit(self, draw: ImageDraw.ImageDraw, text: str, width: int) -> ImageFont.ImageFont:
        font = None
        for pt in range(PCT_MAX_PT, PCT_MIN_PT - 1, -4):
            font = self._pct_fonts.get(pt)
            if font is None:
                font = self._pct_fonts[pt] = _font(SEMIBOLD, pt)
            l, _, r, _ = draw.textbbox((0, 0), text, font=font)
            if r - l <= width:
                return font
        return font

    # -- animated output ----------------------------------------------------

    def _animate(self, base: Image.Image) -> bytes:
        assert self._clip is not None
        pos = (DISPLAY_SIZE[0] - GIF_INSET - GIF_SIZE,
               DISPLAY_SIZE[1] - GIF_INSET - GIF_SIZE)
        composed = []
        for frame in self._clip.frames:
            canvas = base.copy()
            canvas.paste(frame, pos)
            composed.append(canvas)

        # One shared palette, built from the text layer plus a sample of
        # clip frames, so the numbers keep the same colour in every frame
        # and the encoder only stores the pixels that change (the clip).
        sample = Image.new("RGB", (DISPLAY_SIZE[0] * 2, DISPLAY_SIZE[1]))
        sample.paste(composed[0], (0, 0))
        sample.paste(composed[len(composed) // 2], (DISPLAY_SIZE[0], 0))
        palette = sample.quantize(colors=GIF_COLORS, method=Image.Quantize.MEDIANCUT)
        frames = [c.quantize(palette=palette, dither=Image.Dither.NONE) for c in composed]

        buf = io.BytesIO()
        frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:],
                       duration=self._clip.durations, loop=0, optimize=True,
                       disposal=1)
        return buf.getvalue()
