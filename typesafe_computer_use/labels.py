"""Naming the controls nobody labelled.

An icon-only button is invisible twice over: OCR finds no text in it, and the accessibility tree
carries it with an empty label. It is still a real control with a real frame; the one thing missing
is a name. A writer whose model reads images can supply one: the unlabelled controls are boxed and
numbered on a crop of the capture, and one request names them all.

It costs a request, so it is asked once per layout (the same app with the same controls in the same
places is the same answer), only when the host turned it on, and only with a writer that reads images.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace

from PIL import Image, ImageDraw, ImageFont

from .models import AxNode, Screen
from .report import FONT_PATH
from .writer import Writer, WriterError, compose_icon_names

PAD_PX = 24
WHOLE_SCREEN = 0.6
MIN_EDGE_PX = 240
MAX_ICONS = 24

Layout = tuple[str, tuple[tuple[str, int, int, int, int], ...]]


def bounds(screen: Screen, nodes: list[AxNode]) -> tuple[int, int, int, int]:
    """The part of the capture worth sending: everything the controls cover, plus slack.

    A window button is sixteen points across, eight pixels once a whole screen is shrunk to the edge
    a model reads: too small to recognise. The same icon in a crop of its own corner stays legible.

    `PAD_PX` of slack shows what each icon sits beside. A crop over `WHOLE_SCREEN` of the capture
    sends the whole capture instead, and every side is at least `MIN_EDGE_PX`, since a sliver tells
    the model nothing about the app.
    """
    width, height, scale = screen.image.width, screen.image.height, screen.scale
    left = max(0, int(min(n.x for n in nodes) * scale) - PAD_PX)
    top = max(0, int(min(n.y for n in nodes) * scale) - PAD_PX)
    right = min(width, int(max(n.x + n.w for n in nodes) * scale) + PAD_PX)
    bottom = min(height, int(max(n.y + n.h for n in nodes) * scale) + PAD_PX)
    if (right - left) * (bottom - top) > WHOLE_SCREEN * width * height:
        return 0, 0, width, height
    return left, top, min(max(right, left + MIN_EDGE_PX), width), min(max(bottom, top + MIN_EDGE_PX), height)


def draw(screen: Screen, nodes: list[AxNode]) -> Image.Image:
    """The crop, with every control boxed in red and numbered by its place in `nodes`."""
    left, top, right, bottom = bounds(screen, nodes)
    crop = screen.image.crop((left, top, right, bottom)).convert("RGB")
    pen = ImageDraw.Draw(crop)
    scale = screen.scale
    try:
        font = ImageFont.truetype(FONT_PATH, int(13 * scale))
    except OSError:
        font = ImageFont.load_default()
    for i, node in enumerate(nodes):
        x1, y1 = node.x * scale - left, node.y * scale - top
        pen.rectangle((x1, y1, x1 + node.w * scale, y1 + node.h * scale), outline=(255, 0, 0), width=2)
        pen.text((x1, max(0, y1 - 15 * scale)), str(i), fill=(255, 0, 0), font=font)
    return crop


@dataclass(frozen=True)
class Asked:
    """One naming request, for the run folder: the boxes sent, the names kept, and the crop itself."""

    app: str
    boxes: list[dict]
    names: dict[int, str]
    seconds: float
    error: str | None
    image: Image.Image

    def record(self) -> dict:
        return {
            "app": self.app,
            "boxes": self.boxes,
            "names": {str(box): name for box, name in self.names.items()},
            "seconds": self.seconds,
            "error": self.error,
        }


class IconNames:
    """Names unlabelled controls, remembering each layout it has named. One belongs to one run.

    The key is the app plus where the controls are, so a toolbar that stays put is paid for once
    however many steps look at it, and a screen that rearranges itself is named again. A request
    that fails is remembered as naming nothing, since asking again next step would fail the same way.
    """

    def __init__(self) -> None:
        self.seen: dict[Layout, dict[int, str]] = {}
        self.asked: list[Asked] = []

    def name(self, writer: Writer, screen: Screen, nodes: list[AxNode]) -> list[AxNode]:
        """The controls the model could name, each carrying its name as its label. One request names
        the first `MAX_ICONS` at most: past that the crop turns into a thicket of numbers."""
        nodes = nodes[:MAX_ICONS]
        key = (screen.app, tuple((n.role, round(n.x), round(n.y), round(n.w), round(n.h)) for n in nodes))
        if key not in self.seen:
            self.seen[key] = self.ask(writer, screen, nodes)
        named = self.seen[key]
        return [replace(node, label=named[i]) for i, node in enumerate(nodes) if i in named]

    def ask(self, writer: Writer, screen: Screen, nodes: list[AxNode]) -> dict[int, str]:
        image = draw(screen, nodes)
        started = time.perf_counter()
        names: dict[int, str] = {}
        error = None
        try:
            names = compose_icon_names(writer, screen.app, [n.role_word for n in nodes], image)
        except WriterError as e:
            error = str(e)
        boxes = [{"box": i, "role": n.role, "frame": [n.x, n.y, n.w, n.h]} for i, n in enumerate(nodes)]
        self.asked.append(Asked(screen.app, boxes, names, round(time.perf_counter() - started, 3), error, image))
        return names

    def take(self) -> list[Asked]:
        """The requests made since the last call, oldest first."""
        asked, self.asked = self.asked, []
        return asked
