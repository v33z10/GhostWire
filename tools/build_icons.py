"""GhostWire icon pipeline.

Every icon is declared once as a list of vector primitives on a 24x24 grid.
The same declarations are used to produce:

* ``assets/icons/<theme>/<name>@1x.png``   (24 px, UI baseline)
* ``assets/icons/<theme>/<name>@2x.png``   (48 px)
* ``assets/icons/<theme>/<name>@3x.png``   (72 px, runtime master)
* ``assets/icons/mask/<name>@3x.png``      (white alpha mask, tinted at runtime)
* ``assets/icons/svg/<name>.svg``          (editable source)

Rendering is supersampled 8x and downscaled with LANCZOS, which yields clean
edges on every DPI scale without shipping a rasteriser at runtime.

Usage::

    python tools/build_icons.py            # rebuild assets
    python tools/build_icons.py --sheet    # rebuild + contact sheet in docs/
"""

from __future__ import annotations

import argparse
import math
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets" / "icons"
DOCS = ROOT / "docs"

GRID = 24.0
SUPERSAMPLE = 8
STROKE = 1.7

THEMES = {
    "dark": "#E6EDF3",   # light strokes on the dark theme
    "light": "#10161D",  # dark strokes on the light theme
}

Point = tuple[float, float]


# ---------------------------------------------------------------------------
# Primitive model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Line:
    points: tuple[Point, ...]
    width: float = STROKE
    closed: bool = False
    fill: bool = False


@dataclass(frozen=True)
class Arc:
    cx: float
    cy: float
    r: float
    start: float
    end: float
    width: float = STROKE


@dataclass(frozen=True)
class Circle:
    cx: float
    cy: float
    r: float
    width: float = STROKE
    fill: bool = False


@dataclass(frozen=True)
class RRect:
    x1: float
    y1: float
    x2: float
    y2: float
    radius: float
    width: float = STROKE
    fill: bool = False


@dataclass(frozen=True)
class Ellipse:
    cx: float
    cy: float
    rx: float
    ry: float
    width: float = STROKE
    fill: bool = False


@dataclass(frozen=True)
class Pie:
    cx: float
    cy: float
    r: float
    start: float
    end: float
    fill_color: str | None = None


Shape = Line | Arc | Circle | RRect | Ellipse | Pie


def line(*pts: Point, width: float = STROKE) -> Line:
    return Line(tuple(pts), width=width)


def poly(points: Sequence[Point], width: float = STROKE, closed: bool = False) -> Line:
    return Line(tuple(points), width=width, closed=closed)


def polyfill(points: Sequence[Point]) -> Line:
    return Line(tuple(points), closed=True, fill=True)


def circle(cx: float, cy: float, r: float, width: float = STROKE, fill: bool = False) -> Circle:
    return Circle(cx, cy, r, width=width, fill=fill)


def dot(cx: float, cy: float, r: float = 1.1) -> Circle:
    return Circle(cx, cy, r, fill=True)


def arc(cx: float, cy: float, r: float, start: float, end: float, width: float = STROKE) -> Arc:
    return Arc(cx, cy, r, start, end, width=width)


def rrect(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    width: float = STROKE,
    fill: bool = False,
) -> RRect:
    return RRect(x1, y1, x2, y2, radius, width=width, fill=fill)


def ellipse(cx: float, cy: float, rx: float, ry: float, width: float = STROKE) -> Ellipse:
    return Ellipse(cx, cy, rx, ry, width=width)


def pie(cx: float, cy: float, r: float, start: float, end: float) -> Pie:
    return Pie(cx, cy, r, start, end)


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------


def _polar(cx: float, cy: float, r: float, deg: float) -> Point:
    rad = math.radians(deg)
    return (cx + r * math.cos(rad), cy + r * math.sin(rad))


def _scaled(value: float, scale: float) -> float:
    return value * scale


# ---------------------------------------------------------------------------
# Icon declarations
# ---------------------------------------------------------------------------


def _play() -> list[Shape]:
    return [polyfill([(9.4, 6.5), (18.4, 12.0), (9.4, 17.5)])]


def _stop() -> list[Shape]:
    return [rrect(7.8, 7.8, 16.2, 16.2, 2.0, fill=True)]


def _freeze() -> list[Shape]:
    """Snowflake: three axes with short forks."""
    shapes: list[Shape] = []
    for axis in (30.0, 90.0, 150.0):
        for direction in (axis, axis + 180.0):
            shapes.append(
                line(_polar(12.0, 12.0, 2.2, direction), _polar(12.0, 12.0, 7.8, direction), width=1.6)
            )
            for branch in (-38.0, 38.0):
                shapes.append(
                    line(
                        _polar(12.0, 12.0, 4.8, direction),
                        _polar(12.0, 12.0, 7.0, direction + branch),
                        width=1.4,
                    )
                )
    return shapes


def _teleport() -> list[Shape]:
    """Double chevron: motion / displacement."""
    return [
        poly([(5.0, 7.0), (10.0, 12.0), (5.0, 17.0)], width=2.0),
        poly([(12.0, 7.0), (17.0, 12.0), (12.0, 17.0)], width=2.0),
        line((20.0, 7.0), (20.0, 17.0), width=2.0),
    ]


def _timer() -> list[Shape]:
    return [
        line((10.0, 3.4), (14.0, 3.4)),
        line((12.0, 3.4), (12.0, 5.4)),
        circle(12.0, 12.6, 7.2),
        line((12.0, 12.6), (12.0, 8.6)),
        line((12.0, 12.6), (15.2, 14.0)),
    ]


def _pulse() -> list[Shape]:
    return [
        poly(
            [
                (3.0, 12.0),
                (6.6, 12.0),
                (8.6, 6.6),
                (11.8, 17.4),
                (14.2, 9.4),
                (16.0, 12.0),
                (21.0, 12.0),
            ]
        )
    ]


def _code() -> list[Shape]:
    return [
        poly([(9.0, 7.0), (4.6, 12.0), (9.0, 17.0)]),
        poly([(15.0, 7.0), (19.4, 12.0), (15.0, 17.0)]),
        line((13.6, 5.4), (10.4, 18.6)),
    ]


def _keyboard() -> list[Shape]:
    shapes: list[Shape] = [rrect(2.6, 6.0, 21.4, 18.0, 3.4)]
    for x in (6.6, 10.0, 13.4, 16.8):
        shapes.append(dot(x, 10.2, 0.95))
    shapes.append(line((8.4, 14.4), (15.6, 14.4), width=1.5))
    return shapes


def _mouse() -> list[Shape]:
    return [
        rrect(7.0, 2.6, 17.0, 21.4, 5.0),
        line((12.0, 3.2), (12.0, 9.4), width=1.5),
        line((7.3, 9.4), (16.7, 9.4), width=1.5),
    ]


def _arrow_head(apex: Point, direction: Point, size: float = 2.4, spread: float = 42.0) -> Line:
    """Two wings forming a chevron whose tip sits on ``apex``."""
    length = math.hypot(*direction) or 1.0
    ux, uy = direction[0] / length, direction[1] / length
    wings: list[Point] = []
    for sign in (1, -1):
        angle = math.radians(spread * sign)
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        rx = ux * cos_a - uy * sin_a
        ry = ux * sin_a + uy * cos_a
        wings.append((apex[0] + rx * size, apex[1] + ry * size))
    return poly([wings[0], apex, wings[1]], width=1.8)


def _reset() -> list[Shape]:
    """Circular arrow: gap on the upper right, chevron at the open end."""
    cx, cy, r = 12.0, 12.2, 7.2
    shapes: list[Shape] = [arc(cx, cy, r, 305, 235, width=1.8)]
    start = _polar(cx, cy, r, 305)
    # The head points against the direction of travel (counter-clockwise).
    direction = (math.sin(math.radians(305)), -math.cos(math.radians(305)))
    shapes.append(_arrow_head(start, direction, size=2.5))
    return shapes


def _sound_core() -> list[Shape]:
    return [
        polyfill([(3.6, 9.4), (7.0, 9.4), (11.0, 5.4), (11.0, 18.6), (7.0, 14.6), (3.6, 14.6)]),
    ]


def _sound_on() -> list[Shape]:
    return [
        *_sound_core(),
        arc(11.0, 12.0, 4.4, -55, 55, width=1.6),
        arc(11.0, 12.0, 7.4, -55, 55, width=1.6),
    ]


def _sound_off() -> list[Shape]:
    return [
        *_sound_core(),
        line((14.6, 9.6), (20.2, 14.8), width=1.6),
        line((20.2, 9.6), (14.6, 14.8), width=1.6),
    ]


def _preview() -> list[Shape]:
    return [
        circle(12.0, 12.0, 8.4, width=1.6),
        polyfill([(9.8, 8.2), (16.2, 12.0), (9.8, 15.8)]),
    ]


def _info() -> list[Shape]:
    return [
        circle(12.0, 12.0, 8.4, width=1.6),
        dot(12.0, 8.0, 1.15),
        line((12.0, 11.2), (12.0, 16.4), width=1.8),
    ]


def _plus() -> list[Shape]:
    return [line((12.0, 5.4), (12.0, 18.6), width=1.9), line((5.4, 12.0), (18.6, 12.0), width=1.9)]


def _trash() -> list[Shape]:
    return [
        line((4.4, 7.0), (19.6, 7.0)),
        line((9.6, 4.6), (14.4, 4.6)),
        poly([(6.6, 7.0), (7.8, 19.4), (16.2, 19.4), (17.4, 7.0)]),
        line((10.4, 10.2), (10.6, 16.2), width=1.4),
        line((13.6, 10.2), (13.4, 16.2), width=1.4),
    ]


def _close() -> list[Shape]:
    return [line((6.4, 6.4), (17.6, 17.6), width=1.8), line((17.6, 6.4), (6.4, 17.6), width=1.8)]


def _chevron_down() -> list[Shape]:
    return [poly([(7.0, 10.0), (12.0, 15.0), (17.0, 10.0)], width=1.8)]


def _chevron_up() -> list[Shape]:
    return [poly([(7.0, 14.0), (12.0, 9.0), (17.0, 14.0)], width=1.8)]


def _chevron_left() -> list[Shape]:
    return [poly([(14.5, 6.5), (9.0, 12.0), (14.5, 17.5)], width=1.8)]


def _shield() -> list[Shape]:
    return [
        poly(
            [
                (12.0, 3.4),
                (19.2, 6.2),
                (19.2, 11.6),
                (17.7, 15.1),
                (15.2, 17.7),
                (12.0, 19.6),
                (8.8, 17.7),
                (6.3, 15.1),
                (4.8, 11.6),
                (4.8, 6.2),
            ],
            closed=True,
            width=1.5,
        ),
        poly([(8.8, 11.8), (11.1, 14.2), (15.4, 9.4)], width=1.7),
    ]


def _check() -> list[Shape]:
    return [poly([(5.6, 12.4), (10.0, 16.8), (18.6, 7.2)], width=2.0)]


def _sliders() -> list[Shape]:
    return [
        line((4.0, 7.2), (20.0, 7.2), width=1.6),
        line((4.0, 12.0), (20.0, 12.0), width=1.6),
        line((4.0, 16.8), (20.0, 16.8), width=1.6),
        circle(14.6, 7.2, 2.3, width=1.6),
        circle(8.4, 12.0, 2.3, width=1.6),
        circle(15.4, 16.8, 2.3, width=1.6),
    ]


def _power() -> list[Shape]:
    return [
        arc(12.0, 12.8, 7.0, 300, 240, width=1.8),
        line((12.0, 3.6), (12.0, 12.2), width=1.9),
    ]


def _pin_top() -> list[Shape]:
    return [
        line((12.0, 4.2), (12.0, 15.4), width=1.8),
        poly([(8.6, 7.6), (12.0, 4.2), (15.4, 7.6)], width=1.8),
        line((6.6, 19.4), (17.4, 19.4), width=1.8),
        line((9.0, 15.4), (15.0, 15.4), width=1.4),
    ]


def _globe() -> list[Shape]:
    return [
        circle(12.0, 12.0, 8.4, width=1.6),
        line((3.6, 12.0), (20.4, 12.0), width=1.5),
        ellipse(12.0, 12.0, 3.8, 8.4, width=1.5),
    ]


def _contrast() -> list[Shape]:
    return [
        circle(12.0, 12.0, 8.4, width=1.6),
        pie(12.0, 12.0, 7.35, -90.0, 90.0),
    ]


def _sun() -> list[Shape]:
    shapes: list[Shape] = [circle(12.0, 12.0, 4.2, width=1.6)]
    for i in range(8):
        angle = i * 45.0
        shapes.append(
            line(
                _polar(12.0, 12.0, 6.6, angle),
                _polar(12.0, 12.0, 9.0, angle),
                width=1.5,
            )
        )
    return shapes


def _alert() -> list[Shape]:
    return [
        poly([(12.0, 4.0), (21.0, 19.4), (3.0, 19.4)], closed=True),
        line((12.0, 9.2), (12.0, 14.0), width=1.8),
        dot(12.0, 16.6, 1.0),
    ]


def _network() -> list[Shape]:
    return [
        dot(12.0, 5.2, 2.0),
        dot(5.6, 18.2, 2.0),
        dot(18.4, 18.2, 2.0),
        line((10.9, 7.0), (6.7, 16.3), width=1.4),
        line((13.1, 7.0), (17.3, 16.3), width=1.4),
        line((7.6, 18.2), (16.4, 18.2), width=1.4),
    ]


def _folder() -> list[Shape]:
    return [
        poly([(3.4, 7.4), (3.4, 18.0), (20.6, 18.0), (20.6, 9.0), (11.4, 9.0), (9.4, 6.4), (3.4, 6.4)]),
        line((3.4, 9.6), (20.6, 9.6), width=1.3),
    ]


def _dot() -> list[Shape]:
    return [circle(12.0, 12.0, 5.0, fill=True)]


def _logo() -> list[Shape]:
    """Ghost mark: dome, skirt, eyes."""
    return [
        arc(12.0, 12.6, 7.2, 180, 360, width=1.9),
        line((4.8, 12.6), (4.8, 17.6), width=1.9),
        line((19.2, 12.6), (19.2, 17.6), width=1.9),
        poly(
            [
                (4.8, 17.6),
                (6.6, 20.6),
                (8.4, 17.6),
                (10.2, 20.6),
                (12.0, 17.6),
                (13.8, 20.6),
                (15.6, 17.6),
                (17.4, 20.6),
                (19.2, 17.6),
            ],
            width=1.9,
        ),
        dot(9.5, 11.8, 1.2),
        dot(14.5, 11.8, 1.2),
    ]


ICONS: dict[str, Callable[[], list[Shape]]] = {
    "check": _check,
    "chevron-down": _chevron_down,
    "chevron-left": _chevron_left,
    "chevron-up": _chevron_up,
    "close": _close,
    "code": _code,
    "contrast": _contrast,
    "dot": _dot,
    "folder": _folder,
    "freeze": _freeze,
    "globe": _globe,
    "info": _info,
    "keyboard": _keyboard,
    "logo": _logo,
    "mouse": _mouse,
    "network": _network,
    "pin-top": _pin_top,
    "play": _play,
    "plus": _plus,
    "power": _power,
    "preview": _preview,
    "pulse": _pulse,
    "reset": _reset,
    "shield": _shield,
    "sliders": _sliders,
    "stop": _stop,
    "sun": _sun,
    "teleport": _teleport,
    "timer": _timer,
    "trash": _trash,
    "alert": _alert,
    "sound-on": _sound_on,
    "sound-off": _sound_off,
}


# ---------------------------------------------------------------------------
# Raster rendering
# ---------------------------------------------------------------------------


def render(shapes: Iterable[Shape], color: str, size: int, grid: float = GRID) -> Image.Image:
    """Render vector shapes to a transparent RGBA image of ``size`` px."""
    px_per_unit = (size / grid) * SUPERSAMPLE
    canvas = int(round(grid * px_per_unit))
    img = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    def P(point: Point) -> Point:
        return (point[0] * px_per_unit, point[1] * px_per_unit)

    for shape in shapes:
        if isinstance(shape, Line):
            width_px = max(1, int(round(shape.width * px_per_unit)))
            pts = [P(p) for p in shape.points]
            if shape.fill:
                draw.polygon(pts, fill=color)
            else:
                seq = pts + [pts[0]] if shape.closed else pts
                draw.line(seq, fill=color, width=width_px, joint="curve")
                # Round caps: Pillow leaves them square.
                radius = width_px / 2.0
                for p in (pts if not shape.closed else ()):
                    _stamp(draw, p, radius, color)
        elif isinstance(shape, Circle):
            width_px = max(1, int(round(shape.width * px_per_unit)))
            bbox = [
                (shape.cx - shape.r) * px_per_unit,
                (shape.cy - shape.r) * px_per_unit,
                (shape.cx + shape.r) * px_per_unit,
                (shape.cy + shape.r) * px_per_unit,
            ]
            if shape.fill:
                draw.ellipse(bbox, fill=color)
            else:
                draw.ellipse(bbox, outline=color, width=width_px)
        elif isinstance(shape, RRect):
            width_px = max(1, int(round(shape.width * px_per_unit)))
            bbox = [
                shape.x1 * px_per_unit,
                shape.y1 * px_per_unit,
                shape.x2 * px_per_unit,
                shape.y2 * px_per_unit,
            ]
            if shape.fill:
                draw.rounded_rectangle(bbox, radius=shape.radius * px_per_unit, fill=color)
            else:
                draw.rounded_rectangle(
                    bbox,
                    radius=shape.radius * px_per_unit,
                    outline=color,
                    width=width_px,
                )
        elif isinstance(shape, Ellipse):
            width_px = max(1, int(round(shape.width * px_per_unit)))
            bbox = [
                (shape.cx - shape.rx) * px_per_unit,
                (shape.cy - shape.ry) * px_per_unit,
                (shape.cx + shape.rx) * px_per_unit,
                (shape.cy + shape.ry) * px_per_unit,
            ]
            if shape.fill:
                draw.ellipse(bbox, fill=color)
            else:
                draw.ellipse(bbox, outline=color, width=width_px)
        elif isinstance(shape, Pie):
            bbox = [
                (shape.cx - shape.r) * px_per_unit,
                (shape.cy - shape.r) * px_per_unit,
                (shape.cx + shape.r) * px_per_unit,
                (shape.cy + shape.r) * px_per_unit,
            ]
            draw.pieslice(bbox, shape.start, shape.end, fill=color)
        elif isinstance(shape, Arc):
            width_px = max(1, int(round(shape.width * px_per_unit)))
            bbox = [
                (shape.cx - shape.r) * px_per_unit,
                (shape.cy - shape.r) * px_per_unit,
                (shape.cx + shape.r) * px_per_unit,
                (shape.cy + shape.r) * px_per_unit,
            ]
            draw.arc(bbox, shape.start, shape.end, fill=color, width=width_px)
            start = _polar(shape.cx, shape.cy, shape.r, shape.start)
            end = _polar(shape.cx, shape.cy, shape.r, shape.end)
            _stamp(draw, P(start), width_px / 2.0, color)
            _stamp(draw, P(end), width_px / 2.0, color)

    return img.resize((size, size), Image.LANCZOS)


def _stamp(draw: ImageDraw.ImageDraw, center: Point, radius: float, color: str) -> None:
    draw.ellipse(
        [center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius],
        fill=color,
    )


# ---------------------------------------------------------------------------
# SVG export
# ---------------------------------------------------------------------------


def _fmt(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text or "0"


def svg_document(shapes: Iterable[Shape], color: str = "currentColor") -> str:
    body: list[str] = []
    for shape in shapes:
        if isinstance(shape, Line):
            if shape.fill:
                pts = " ".join(f"{_fmt(x)},{_fmt(y)}" for x, y in shape.points)
                body.append(f'  <polygon points="{pts}" fill="{color}"/>')
            else:
                pts = " ".join(f"{_fmt(x)},{_fmt(y)}" for x, y in shape.points)
                tag = "polygon" if shape.closed else "polyline"
                body.append(
                    f'  <{tag} points="{pts}" fill="none" stroke="{color}" '
                    f'stroke-width="{_fmt(shape.width)}" stroke-linecap="round" '
                    f'stroke-linejoin="round"/>'
                )
        elif isinstance(shape, Circle):
            if shape.fill:
                body.append(
                    f'  <circle cx="{_fmt(shape.cx)}" cy="{_fmt(shape.cy)}" r="{_fmt(shape.r)}" fill="{color}"/>'
                )
            else:
                body.append(
                    f'  <circle cx="{_fmt(shape.cx)}" cy="{_fmt(shape.cy)}" r="{_fmt(shape.r)}" '
                    f'fill="none" stroke="{color}" stroke-width="{_fmt(shape.width)}"/>'
                )
        elif isinstance(shape, RRect):
            paint = f'fill="{color}"' if shape.fill else f'fill="none" stroke="{color}" stroke-width="{_fmt(shape.width)}"'
            body.append(
                f'  <rect x="{_fmt(shape.x1)}" y="{_fmt(shape.y1)}" '
                f'width="{_fmt(shape.x2 - shape.x1)}" height="{_fmt(shape.y2 - shape.y1)}" '
                f'rx="{_fmt(shape.radius)}" {paint}/>'
            )
        elif isinstance(shape, Arc):
            start = _polar(shape.cx, shape.cy, shape.r, shape.start)
            end = _polar(shape.cx, shape.cy, shape.r, shape.end)
            large = 1 if (shape.end - shape.start) % 360 > 180 else 0
            body.append(
                f'  <path d="M {_fmt(start[0])} {_fmt(start[1])} '
                f'A {_fmt(shape.r)} {_fmt(shape.r)} 0 {large} 1 {_fmt(end[0])} {_fmt(end[1])}" '
                f'fill="none" stroke="{color}" stroke-width="{_fmt(shape.width)}" stroke-linecap="round"/>'
            )
        elif isinstance(shape, Ellipse):
            paint = (
                f'fill="{color}"'
                if shape.fill
                else f'fill="none" stroke="{color}" stroke-width="{_fmt(shape.width)}"'
            )
            body.append(
                f'  <ellipse cx="{_fmt(shape.cx)}" cy="{_fmt(shape.cy)}" '
                f'rx="{_fmt(shape.rx)}" ry="{_fmt(shape.ry)}" {paint}/>'
            )
        elif isinstance(shape, Pie):
            start = _polar(shape.cx, shape.cy, shape.r, shape.start)
            end = _polar(shape.cx, shape.cy, shape.r, shape.end)
            large = 1 if (shape.end - shape.start) % 360 > 180 else 0
            body.append(
                f'  <path d="M {_fmt(shape.cx)} {_fmt(shape.cy)} '
                f'L {_fmt(start[0])} {_fmt(start[1])} '
                f'A {_fmt(shape.r)} {_fmt(shape.r)} 0 {large} 1 {_fmt(end[0])} {_fmt(end[1])} Z" '
                f'fill="{color}"/>'
            )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
        'viewBox="0 0 24 24" fill="none">\n' + "\n".join(body) + "\n</svg>\n"
    )


# ---------------------------------------------------------------------------
# App icon
# ---------------------------------------------------------------------------


def build_app_icon() -> None:
    """Compose app.ico/app.png from assets/app-icon.png, or fall back to the ghost."""
    source = ROOT / "assets" / "app-icon.png"
    if source.is_file():
        img = Image.open(source).convert("RGBA")
        bbox = img.getchannel("A").getbbox()
        if bbox:
            img = img.crop(bbox)
        side = max(img.size)
        pad = int(side * 0.08)
        canvas = Image.new("RGBA", (side + 2 * pad, side + 2 * pad), (0, 0, 0, 0))
        canvas.alpha_composite(img, ((canvas.width - img.width) // 2, (canvas.height - img.height) // 2))
        icon = canvas.resize((256, 256), Image.LANCZOS)
    else:
        scale = 8
        base = 256
        canvas_size = base * scale
        canvas = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
        glyph = render(_logo(), "#FF8A3D", canvas_size)
        canvas.alpha_composite(glyph)
        icon = canvas.resize((base, base), Image.LANCZOS)
    DOCS.mkdir(parents=True, exist_ok=True)
    (ROOT / "assets").mkdir(parents=True, exist_ok=True)
    icon.save(
        ROOT / "assets" / "app.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    icon.save(ROOT / "assets" / "app.png")


# ---------------------------------------------------------------------------
# Contact sheet (visual QA)
# ---------------------------------------------------------------------------


def build_sheet(theme: str, out: Path) -> None:
    names = sorted(ICONS)
    cell = 88
    cols = 8
    rows = math.ceil(len(names) / cols)
    sheet = Image.new("RGBA", (cols * cell, rows * cell), "#0E1116" if theme == "dark" else "#F4F6F8")
    for index, name in enumerate(names):
        img = render(ICONS[name](), THEMES[theme], 48)
        x = (index % cols) * cell
        y = (index // cols) * cell
        sheet.alpha_composite(img, (x + (cell - 48) // 2, y + 14))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def build_all() -> None:
    for directory in ("dark", "light", "mask", "svg"):
        target = ASSETS / directory
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)

    for name, factory in ICONS.items():
        shapes = factory()
        for theme, color in THEMES.items():
            for scale in (1, 2, 3):
                render(shapes, color, 24 * scale).save(ASSETS / theme / f"{name}@{scale}x.png")
        render(shapes, "#FFFFFF", 72).save(ASSETS / "mask" / f"{name}@3x.png")
        (ASSETS / "svg" / f"{name}.svg").write_text(svg_document(shapes), encoding="utf-8")

    build_app_icon()


def main() -> None:
    parser = argparse.ArgumentParser(description="Build GhostWire icon assets")
    parser.add_argument("--sheet", action="store_true", help="also write a contact sheet to docs/")
    args = parser.parse_args()
    build_all()
    if args.sheet:
        build_sheet("dark", DOCS / "icons_dark.png")
        build_sheet("light", DOCS / "icons_light.png")
    count = len(list((ASSETS / "dark").glob("*.png")))
    print(f"icons: {len(ICONS)} names, {count} dark PNGs, {count} light PNGs")


if __name__ == "__main__":
    main()
