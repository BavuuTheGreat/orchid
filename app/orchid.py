"""Procedural Phalaenopsis orchid engine.

Builds the whole bloom as a sequence of keyframes on a fixed character grid.
Each cell of each keyframe holds three bytes: material, luminance, tone.
The browser interpolates between keyframes and turns luminance into
characters and colour, so Python owns all geometry and timing.

Run `python -m app.orchid [seconds]` to preview a frame in a true-colour terminal.
"""

from __future__ import annotations

import base64
import math
import sys

import numpy as np

COLS, ROWS = 84, 77
ASPECT = 0.6  # glyph width / line height; the browser draws with the same ratio
CX = COLS * ASPECT / 2  # horizontal centre in "row units"
FY = 27.0  # flower centre row
STEM_BOTTOM = 70.0

EMPTY, STEM, LEAF, PETAL, LIP, CALLUS, COLUMN, BUD = range(8)

# Colour stops per material: (tone, rgb). Tone 0..1 picks a colour along the stops.
PALETTE = {
    STEM: [(0.0, (74, 102, 66)), (1.0, (150, 178, 118))],
    LEAF: [(0.0, (38, 64, 46)), (0.6, (78, 112, 74)), (1.0, (150, 180, 128))],
    PETAL: [(0.0, (250, 240, 246)), (0.35, (236, 196, 228)), (0.7, (214, 140, 200)), (1.0, (176, 72, 150))],
    LIP: [(0.0, (250, 168, 214)), (0.45, (222, 70, 160)), (1.0, (150, 24, 100))],
    CALLUS: [(0.0, (255, 226, 150)), (1.0, (226, 160, 60))],
    COLUMN: [(0.0, (252, 246, 236)), (1.0, (240, 206, 214))],
    BUD: [(0.0, (110, 142, 92)), (0.5, (196, 196, 170)), (1.0, (238, 186, 220))],
}

# Timeline in seconds. The browser uses the same numbers for light, pulse and text.
TIMELINE = {
    "stem": (3.5, 10.5),
    "leaves": (5.0, 11.5),
    "bracts": (8.0, 11.0),
    "bud": (9.5, 14.5),
    "spike": (9.0, 13.5),
    "spike_buds": (11.5, 15.5),
    "dorsal": (14.5, 20.0),
    "lateral": (15.4, 21.2),
    "petal_l": (16.8, 23.6),
    "petal_r": (17.5, 24.3),
    "lip": (21.8, 27.5),
    "column": (22.4, 26.5),
    "final": 28.0,
    "message": 29.5,
}
KEY_START, KEY_END, KEY_STEP = 3.0, 28.5, 0.25

_xs = (np.arange(COLS) + 0.5) * ASPECT
_ys = np.arange(ROWS) + 0.5
X, Y = np.meshgrid(_xs, _ys)
_rng = np.random.default_rng(7)
NOISE = _rng.random((ROWS, COLS))  # fixed per-cell grain


def clamp01(x):
    return np.clip(x, 0.0, 1.0)


def smoothstep(a, b, x):
    t = clamp01((x - a) / (b - a))
    return t * t * (3 - 2 * t)


def ease(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * t * (t * (t * 6 - 15) + 10)  # smootherstep


def ease_out(t):
    t = min(max(t, 0.0), 1.0)
    return 1 - (1 - t) ** 3


def progress(t, key):
    a, b = TIMELINE[key]
    return min(max((t - a) / (b - a), 0.0), 1.0)


def blade(ox, oy, angle, length, width, peak=0.55, blunt=0.7, bend=0.0, wave=0.0, seed=0.0):
    """Petal-like blade from (ox, oy). angle 0 points up, positive turns clockwise.

    Returns u (0 base .. 1 tip), v (-1..1 across), e (distance inside the edge, in rows).
    """
    dx, dy = X - ox, Y - oy
    ax, ay = math.sin(angle), -math.cos(angle)
    u = (dx * ax + dy * ay) / max(length, 1e-3)
    s = dx * -ay + dy * ax
    s = s - bend * length * u * u
    k = math.log(0.5) / math.log(peak)
    uc = clamp01(u)
    w = width * np.sin(np.pi * uc**k) ** blunt
    if wave:
        w = w * (1 + wave * np.sin(uc * 11 + seed))
    e = np.where((u >= 0) & (u <= 1), w - np.abs(s), -9.0)
    v = s / np.maximum(w, 1e-3)
    return u, v, e


def ellipse(cx, cy, rx, ry):
    d = np.sqrt(((X - cx) / rx) ** 2 + ((Y - cy) / ry) ** 2)
    return (1 - d) * min(rx, ry), d


def cover(e, soft=0.55):
    return smoothstep(-0.25, soft, e)


class Canvas:
    """Back-to-front compositor with soft edges and cast shadows."""

    def __init__(self):
        self.lum = np.zeros((ROWS, COLS))
        self.tone = np.zeros((ROWS, COLS))
        self.alpha = np.zeros((ROWS, COLS))
        self.mat = np.zeros((ROWS, COLS), dtype=np.uint8)

    def put(self, mat, a, lum, tone, e=None, shadow=0.0):
        if shadow and e is not None:
            halo = smoothstep(-1.8, 0.0, e) * (1 - a)
            self.lum *= 1 - shadow * halo
        self.lum = self.lum * (1 - a) + lum * a
        self.tone = self.tone * (1 - a) + tone * a
        self.alpha = self.alpha * (1 - a) + a
        self.mat = np.where((a > 0.5) | ((self.mat == EMPTY) & (a > 0.03)), mat, self.mat).astype(np.uint8)

    def bytes(self):
        tone = np.where(self.alpha > 1e-3, self.tone / np.maximum(self.alpha, 1e-3), 0)
        lum = clamp01(self.lum)
        mat = np.where(lum > 0.02, self.mat, EMPTY)
        out = np.stack([mat, np.round(lum * 255), np.round(clamp01(tone) * 255)], axis=-1)
        return out.astype(np.uint8)


# ---------------------------------------------------------------- stem & leaves


def stem_x(y):
    s = (STEM_BOTTOM - y) / (STEM_BOTTOM - FY)
    return CX + 2.0 * np.sin(np.pi * s) * (1 - 0.3 * s) + 0.25


def draw_stem(cv, t):
    p = ease(progress(t, "stem"))
    if p <= 0:
        return
    tip = STEM_BOTTOM - p * (STEM_BOTTOM - FY - 2)
    e = 0.42 - np.abs(X - stem_x(Y))
    grown = smoothstep(tip - 0.5, tip + 1.5, Y) * (Y < STEM_BOTTOM + 0.5)
    a = cover(e, 0.35) * grown
    lum = 0.5 + 0.18 * smoothstep(-0.3, 0.3, X - stem_x(Y))  # light from the right
    cv.put(STEM, a, lum, 0.35 + 0.4 * smoothstep(56, 30, Y))

    # two small bracts unfolding where the stem has passed
    pb = progress(t, "bracts")
    for i, (yy, side) in enumerate(((54.0, -1), (42.0, 1))):
        q = ease_out(min(max(pb * 1.6 - i * 0.6, 0.0), 1.0))
        if q <= 0:
            continue
        ox = float(stem_x(np.array(yy)))
        u, v, eb = blade(ox, yy, side * (0.35 + 0.55 * q), 3.0 * q, 0.75 * q, peak=0.35, blunt=0.9)
        cv.put(STEM, cover(eb, 0.3), 0.42 + 0.25 * (1 - u), 0.6, eb, 0.3)


LEAVES = [  # angle, length, width, bend, delay
    (-1.15, 12.0, 3.0, 0.05, 0.25),
    (1.80, 17.5, 4.3, 0.10, 0.10),
    (-1.72, 19.5, 4.6, -0.12, 0.0),
]


def draw_leaves(cv, t):
    pl = progress(t, "leaves")
    for ang, length, width, bend, delay in LEAVES:
        q = min(max((pl - delay) / (1 - delay), 0.0), 1.0)
        if q <= 0:
            continue
        qe = ease(q)
        a0 = math.copysign(0.35, ang)
        u, v, e = blade(CX + 0.4, STEM_BOTTOM, a0 + (ang - a0) * qe, length * (0.15 + 0.85 * qe),
                        width * qe**1.3, peak=0.42, blunt=0.75, bend=bend)
        side = np.sign(bend) if bend else 1
        midrib = np.exp(-(v / 0.12) ** 2)
        sheen = smoothstep(0.1, 0.6, -v * side) * (1 - smoothstep(0.65, 1.0, -v * side))
        lum = 0.38 + 0.32 * smoothstep(0, 1.6, e) + 0.22 * sheen - 0.2 * midrib
        tone = 0.35 + 0.5 * sheen - 0.25 * midrib + 0.15 * (1 - u)
        cv.put(LEAF, cover(e), lum, clamp01(tone), e, 0.45)


# ---------------------------------------------------------------- flower

# name, base offset (dx, dy), final angle, length, width, peak, blunt, bend, timeline key, bud angle
SEPALS = [
    ("lat_l", (-0.3, 0.6), -2.55, 15.5, 5.9, 0.52, 0.62, 0.05, "lateral", -0.22),
    ("lat_r", (0.3, 0.6), 2.55, 15.5, 5.9, 0.52, 0.62, -0.05, "lateral", 0.22),
    ("dorsal", (0.0, -0.4), 0.03, 16.5, 6.6, 0.56, 0.6, 0.02, "dorsal", 0.0),
]
PETALS = [
    ("pet_l", (-0.5, -0.6), -1.37, 19.5, 11.2, 0.6, 0.5, 0.05, "petal_l", -0.12),
    ("pet_r", (0.5, -0.6), 1.37, 19.5, 11.2, 0.6, 0.5, -0.05, "petal_r", 0.12),
]


def draw_tepal(cv, spec, t, seed):
    name, (dx, dy), ang, length, width, peak, blunt, bend, key, bud_ang = spec
    p = progress(t, key)
    if p <= 0:
        return
    pe = ease(p)
    L = length * (0.42 + 0.58 * ease_out(p))
    W = width * (0.2 + 0.8 * pe**1.35)  # widen late: it unfurls
    A = bud_ang + (ang - bud_ang) * pe
    u, v, e = blade(CX + dx, FY + dy, A, L, W, peak, blunt, bend * pe, wave=0.035, seed=seed)

    # fine pink veins fanning from the base, a rosy heart, pale near-white edges
    veins = (0.5 + 0.5 * np.cos(v * np.pi * width * 0.85 + seed)) ** 8 * smoothstep(0.06, 0.25, u) * (1 - smoothstep(0.7, 0.98, u))
    rim = 1 - smoothstep(0, 1.6, e)
    base = 1 - smoothstep(0.0, 0.5, u)
    toplight = smoothstep(6.0, -12.0, Y - FY)  # light falls from above
    lum = (0.62 + 0.16 * smoothstep(0.3, 2.5, e) + 0.16 * toplight - 0.24 * veins - 0.18 * base) * (0.95 + 0.05 * NOISE)
    tone = 0.22 + 0.6 * veins * (1 - 0.5 * u) + 0.55 * base - 0.3 * rim
    tone = tone + 0.35 * (1 - pe)  # backs of petals are pinker while folded
    cv.put(PETAL, cover(e), lum, clamp01(tone), e, 0.5)


def draw_lip(cv, t):
    p = progress(t, "lip")
    if p <= 0:
        return
    pe, po = ease(p), ease_out(p)
    s = 0.35 + 0.65 * po

    # side lobes rising beside the column
    for side in (-1, 1):
        ang = side * (0.2 + 0.4 * pe)
        u, v, e = blade(CX + side * 0.9, FY + 2.2, ang, 5.2 * s, 1.9 * s, peak=0.5, blunt=0.8)
        stripes = (0.5 + 0.5 * np.cos(v * np.pi * 4)) ** 6
        lum = 0.66 + 0.25 * smoothstep(0, 1.0, e) - 0.2 * stripes
        tone = 0.05 + 0.55 * stripes + 0.1 * u
        cv.put(LIP, cover(e, 0.4), lum, clamp01(tone), e, 0.55)
        ey, _ = ellipse(CX + side * 1.3, FY + 1.4, 0.9 * s, 1.5 * s)  # yellow throat, red-flecked
        flecks = (NOISE > 0.6) * 0.8
        cv.put(CALLUS, cover(ey, 0.4) * smoothstep(0.3, 0.8, p), 0.8 - 0.25 * flecks, 0.2 + flecks, ey, 0.0)

    # mid lobe, hanging down
    u, v, e = blade(CX, FY + 1.8, math.pi, 11.0 * s, 4.2 * s, peak=0.45, blunt=1.05)
    spots = (NOISE > 0.62) * smoothstep(0.05, 0.25, u) * (1 - smoothstep(0.55, 0.8, u)) * smoothstep(0.4, 1.2, e)
    lum = 0.74 + 0.22 * smoothstep(0, 1.4, e) - 0.25 * spots
    tone = 0.3 + 0.45 * smoothstep(0.2, 1.0, u) + 0.3 * spots - 0.2 * (1 - smoothstep(0, 1, e))
    cv.put(LIP, cover(e, 0.45), lum, clamp01(tone), e, 0.6)

    # antennae curling from the tip
    tipy = FY + 1.8 + 11.0 * s * 0.97
    ts = np.linspace(0, 1, 24)[:, None, None]
    for side in (-1, 1):
        px = CX + side * (0.3 + 3.4 * ts * po)
        py = tipy - 0.2 + (1.4 * np.sin(np.pi * ts * 0.85) - 1.3 * ts**2) * po
        d = np.min(np.hypot(X - px, Y - py), axis=0)
        e = 0.45 - d
        cv.put(LIP, cover(e, 0.3) * smoothstep(0.3, 0.8, p), 0.7, 0.1, e, 0.0)

    # golden callus
    ec, _ = ellipse(CX, FY + 2.8, 2.1, 1.6)
    flecks = (NOISE > 0.7) * 1.0
    cv.put(CALLUS, cover(ec, 0.5) * smoothstep(0.2, 0.7, p), 0.88 - 0.2 * flecks, 0.25 + 0.3 * NOISE + 0.5 * flecks, ec, 0.4)


def draw_column(cv, t):
    p = ease(progress(t, "column"))
    if p <= 0:
        return
    e, d = ellipse(CX, FY - 0.6, 1.25 * p + 0.01, 2.1 * p + 0.01)
    lum = 0.85 - 0.25 * smoothstep(0.3, 1.0, d)
    tone = smoothstep(0.0, 1.0, (Y - (FY - 0.6)) / 2.2)  # rosy anther cap at the bottom
    cv.put(COLUMN, cover(e, 0.5), lum, tone, e, 0.55)


def draw_bud(cv, t):
    g = ease(progress(t, "bud"))
    fade = 1 - ease(progress(t, "dorsal") * 1.4)
    if g <= 0 or fade <= 0:
        return
    s = (0.25 + 0.75 * g) * (0.75 + 0.25 * fade)
    u, v, e = blade(CX, FY + 2.6, 0.0, 10.5 * s, 3.7 * s, peak=0.42, blunt=0.9)
    sheen = smoothstep(-0.7, -0.2, v) * (1 - smoothstep(-0.2, 0.3, v))
    seams = (0.5 + 0.5 * np.cos(v * np.pi * 2.0)) ** 14
    lum = (0.42 + 0.3 * smoothstep(0, 1.6, e) + 0.25 * sheen - 0.12 * seams) * fade
    tone = clamp01(0.1 + 0.85 * smoothstep(0.05, 0.85, u) * (0.4 + 0.6 * g))
    cv.put(BUD, cover(e) * fade, lum, tone, e, 0.4)


# the spike arches on past the flower and ends in unopened buds, as in a real moth orchid
SPIKE = ((CX + 0.3, FY - 1.0), (CX + 6.0, FY - 24.0), (CX + 18.0, FY - 17.0))


def spike_point(s):
    (x0, y0), (x1, y1), (x2, y2) = SPIKE
    return ((1 - s) ** 2 * x0 + 2 * (1 - s) * s * x1 + s * s * x2,
            (1 - s) ** 2 * y0 + 2 * (1 - s) * s * y1 + s * s * y2)


def draw_spike(cv, t):
    p = ease(progress(t, "spike"))
    if p <= 0:
        return
    px, py = spike_point(np.linspace(0, p, 48)[:, None, None])
    e = 0.5 - np.min(np.hypot(X - px, Y - py), axis=0)
    cv.put(LEAF, cover(e, 0.35), 0.55, 0.85, e, 0.0)  # leaf ramp: reads in any direction
    pb = progress(t, "spike_buds")
    for sb, size, ang, delay in ((0.6, 3.6, -0.2, 0.0), (1.0, 3.0, 2.2, 0.35)):
        q = ease_out(min(max((pb - delay) / (1 - delay), 0.0), 1.0))
        if q <= 0:
            continue
        bx, by = spike_point(sb)
        u, v, eb = blade(bx, by, ang, size * q, size * 0.48 * q, peak=0.5, blunt=0.9)
        sheen = smoothstep(-0.7, -0.1, v) * (1 - smoothstep(-0.1, 0.4, v))
        lum = 0.45 + 0.25 * smoothstep(0, 1.0, eb) + 0.2 * sheen
        cv.put(BUD, cover(eb, 0.35), lum, clamp01(0.15 + 0.75 * u * q), eb, 0.3)


def frame(t: float) -> np.ndarray:
    cv = Canvas()
    draw_leaves(cv, t)
    draw_stem(cv, t)
    draw_spike(cv, t)
    draw_bud(cv, t)
    for i, spec in enumerate(SEPALS):
        draw_tepal(cv, spec, t, seed=i * 1.7)
    for i, spec in enumerate(PETALS):
        draw_tepal(cv, spec, t, seed=4 + i * 2.3)
    draw_lip(cv, t)
    draw_column(cv, t)
    return cv.bytes()


def build_scene() -> dict:
    times = [round(KEY_START + i * KEY_STEP, 3) for i in range(int((KEY_END - KEY_START) / KEY_STEP) + 1)]
    frames = np.stack([frame(t) for t in times])
    return {
        "cols": COLS,
        "rows": ROWS,
        "aspect": ASPECT,
        "flower": [CX / ASPECT, FY],  # flower centre in cell coordinates (col, row)
        "base_row": STEM_BOTTOM,  # where the stalk is anchored; the browser sways everything above it
        "times": times,
        "timeline": TIMELINE,
        "palette": {str(k): [[tone, list(rgb)] for tone, rgb in v] for k, v in PALETTE.items()},
        "frames": base64.b64encode(frames.tobytes()).decode("ascii"),
    }


# ---------------------------------------------------------------- terminal preview

RAMP = " .`,:;~+*xX#@"


def _colour(mat, tone, lum):
    stops = PALETTE[mat]
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if tone <= t1:
            f = (tone - t0) / max(t1 - t0, 1e-6)
            break
    else:
        (t0, c0), (t1, c1), f = stops[-2], stops[-1], 1.0
    k = 0.3 + 0.7 * lum
    return [int((a + (b - a) * f) * k) for a, b in zip(c0, c1)]


def preview(t: float) -> str:
    fr = frame(t)
    lines = []
    for r in range(ROWS):
        row = []
        for c in range(COLS):
            m, l, tn = (int(x) for x in fr[r, c])
            if m == EMPTY:
                row.append(" ")
                continue
            lum = l / 255
            ch = RAMP[min(len(RAMP) - 1, max(1, round(lum * (len(RAMP) - 1) + (NOISE[r, c] - 0.5) * 0.9)))]
            rr, gg, bb = _colour(m, tn / 255, lum)
            row.append(f"\x1b[38;2;{rr};{gg};{bb}m{ch}")
        lines.append("".join(row) + "\x1b[0m")
    return "\n".join(lines)


if __name__ == "__main__":
    print(preview(float(sys.argv[1]) if len(sys.argv) > 1 else 30.0))
