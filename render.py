"""Render the full 480 × 480 square cooler display."""

import io
import math
from datetime import datetime
from functools import lru_cache
from typing import NamedTuple

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont, ImageOps

from library import LAYOUT_STATS, NO_TELEMETRY
from motion import Motion
from sensors import Reading

SIZE = 480


class Palette:
    def __init__(self, appearance: str, accent: str = "") -> None:
        light = appearance == "light"
        self.light = light
        if light:
            self.bg = (222, 229, 237)
            self.surface = (251, 251, 250)
            self.accent = (18, 106, 145)
            self.divider = (196, 210, 222)
            self.text = (16, 36, 52)
            self.muted = (70, 94, 112)
            self.dim = (104, 126, 144)
            self.track = (214, 226, 234)
            self.cpu = (14, 122, 168)
            self.gpu = (196, 98, 42)
            self.ram = (18, 138, 112)
            self.warn = (176, 78, 32)
        else:
            self.bg = (9, 13, 19)
            self.surface = (20, 26, 35)
            self.accent = (103, 212, 255)
            self.divider = (32, 52, 70)
            self.text = (243, 247, 251)
            self.muted = (155, 176, 195)
            self.dim = (109, 132, 152)
            self.track = (22, 36, 52)
            self.cpu = (103, 212, 255)
            self.gpu = (255, 176, 137)
            self.ram = (126, 224, 184)
            self.warn = (255, 160, 110)
        if accent:
            red, green, blue = ImageColor.getrgb(accent)
            scale = 0.54 if light else 1.0
            self.accent = tuple(round(channel * scale) for channel in (red, green, blue))
            self.cpu = self.accent

    def temp(self, value: float | None) -> tuple[int, int, int]:
        if value is None:
            return self.dim
        if self.light:
            if value < 65:
                return (12, 104, 146)
            if value < 80:
                return (168, 104, 16)
            if value < 90:
                return (186, 72, 28)
            return (168, 36, 42)
        if value < 65:
            return (118, 214, 255)
        if value < 80:
            return (255, 196, 92)
        if value < 90:
            return (255, 140, 64)
        return (255, 96, 96)


def _font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    return _load_font(size, bold)


@lru_cache(maxsize=40)
def _load_font(size: int, bold: bool) -> ImageFont.ImageFont:
    path = r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf"
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def _pct(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.0f}%"


def _temp(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.0f}°"


def _clock(mhz: float | None) -> str:
    if mhz is None:
        return "—"
    if mhz >= 1000:
        return f"{mhz / 1000:.2f} GHz"
    return f"{mhz:.0f} MHz"


def _watts(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.0f} W"


def _volts(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.2f} V"


def _rpm(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:,.0f}"


def _rate(kb_s: float | None) -> str:
    if kb_s is None:
        return "—"
    if kb_s >= 1024:
        return f"{kb_s / 1024:.1f} MB/s"
    if kb_s >= 10:
        return f"{kb_s:.0f} KB/s"
    return f"{kb_s:.1f} KB/s"


def _gb(mb: float | None) -> str:
    if mb is None:
        return "—"
    return f"{mb / 1024:.1f}"


def _bar(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], fraction: float | None, color, track) -> None:
    x0, y0, x1, y1 = box
    radius = max(1, (y1 - y0) // 2)
    draw.rounded_rectangle(box, radius=radius, fill=track)
    if fraction is None or fraction <= 0.004:
        return
    fraction = max(0.0, min(1.0, fraction))
    fill_to = x0 + max(y1 - y0, int((x1 - x0) * fraction))
    draw.rounded_rectangle((x0, y0, min(x1, fill_to), y1), radius=radius, fill=color)


def _copy(draw, xy, text, size, color, *, bold=False, anchor="lt", width=None, halo=None):
    font = _font(size, bold)
    if width is not None and draw.textlength(text, font=font) > width:
        end = len(text)
        while end > 1 and draw.textlength(text[:end] + "…", font=font) > width:
            end -= 1
        text = text[:end].rstrip() + "…"
    draw.text(xy, text, font=font, fill=color, anchor=anchor,
              stroke_width=1 if halo else 0, stroke_fill=halo)


@lru_cache(maxsize=4)
def _plate(appearance: str) -> Image.Image:
    palette = Palette(appearance)
    gradient = Image.linear_gradient("L").resize((SIZE, SIZE))
    plate = Image.composite(Image.new("RGB", (SIZE, SIZE), palette.surface),
                            Image.new("RGB", (SIZE, SIZE), palette.bg), gradient)
    haze = Image.new("L", (120, 120))
    ImageDraw.Draw(haze).ellipse((-40, -35, 96, 91), fill=60 if palette.light else 49)
    haze = haze.filter(ImageFilter.GaussianBlur(26)).resize(plate.size, Image.Resampling.BILINEAR)
    tint = (201, 226, 240) if palette.light else (42, 83, 115)
    return Image.composite(Image.new("RGB", plate.size, tint), plate, haze)


class Metric(NamedTuple):
    label: str
    value: str
    detail: str
    color: tuple[int, int, int]
    fraction: float | None = None


def _measurement(value, text, suffix):
    return text(value) + suffix if value is not None else "—"


def _metrics(stats, layout, reading, motion, dt, reduce, now, palette):
    def sensor(field):
        value = getattr(reading, field)
        if not reading.ok or value is None or not math.isfinite(value):
            return None
        return motion.pull(field, value, dt, reduce)

    def processor(key, color):
        temperature = sensor(f"{key}_temp")
        load = sensor(f"{key}_usage")
        details = [_pct(load), _clock(sensor(f"{key}_clock"))]
        if layout == "telemetry":
            details.extend((_watts(sensor(f"{key}_power")), _volts(sensor(f"{key}_voltage"))))
        detail = "  ·  ".join(part for part in details if part != "—")
        return Metric(key.upper(), _temp(temperature), detail or getattr(reading, f"{key}_name"),
                      palette.temp(temperature) if temperature is not None and temperature >= 65 else color,
                      None if load is None else load / 100)

    metrics = []
    for stat in stats:
        if stat == "clock":
            metric = Metric("TIME", now.strftime("%H:%M"), now.strftime("%a %d %b"), palette.accent)
        elif stat == "cpu":
            metric = processor("cpu", palette.cpu)
        elif stat == "gpu":
            metric = processor("gpu", palette.gpu)
        elif stat == "ram":
            load = sensor("ram_load")
            used, total = sensor("ram_used_mb"), sensor("ram_total_mb")
            detail = f"{_gb(used)} / {_gb(total)} GB" if total else "System memory"
            metric = Metric("MEMORY", _pct(load), detail, palette.ram, None if load is None else load / 100)
        elif stat == "cooling":
            pump, fan = sensor("pump_rpm"), sensor("cpu_fan_rpm")
            if pump is not None:
                metric = Metric("COOLING", f"{_rpm(pump)} RPM", f"Pump  ·  Fan {_rpm(fan)}", palette.accent)
            else:
                metric = Metric("COOLING", _measurement(fan, _rpm, " RPM"), "CPU fan", palette.accent)
        elif stat == "network":
            metric = Metric("NETWORK", f"↓ {_rate(sensor('net_down'))}", f"↑ {_rate(sensor('net_up'))}", palette.accent)
        elif stat == "storage":
            drives = reading.disks if reading.ok else ()
            if drives:
                letter, temp, activity = drives[0]
                detail = "  ·  ".join(f"{name.rstrip(':')} {_temp(value)}" for name, value, _ in drives[:3])
                metric = Metric("STORAGE", f"{letter.rstrip(':')}:  {_temp(temp)}", detail,
                                palette.accent, None if activity is None else activity / 100)
            else:
                metric = Metric("STORAGE", "—", "Drive temperature", palette.accent)
        else:
            used, total = sensor("gpu_vram_mb"), sensor("gpu_vram_total_gb")
            metric = Metric("VRAM", _measurement(used, _gb, " GB"),
                            f"{total:.0f} GB total" if total else "Graphics memory", palette.gpu,
                            used / 1024 / total if used is not None and total else None)
        metrics.append(metric)
    return metrics


# Unscaled panel dimensions, column count, row height and default placement.
PANEL_STYLES = {
    "telemetry": (438, 2, 79, "middle-center"),
    "glass": (420, 2, 76, "bottom-center"),
    "split": (438, 2, 66, "bottom-center"),
    "focus": (268, 1, 67, "middle-left"),
    "minimal": (388, 3, 53, "bottom-center"),
}
PANEL_SIZES = {"compact": 0.82, "balanced": 0.94, "large": 1.09}
PANEL_MARGIN = 14


@lru_cache(maxsize=128)
def _geometry(layout, size, position, count, header):
    width, columns, height, default = PANEL_STYLES.get(layout, PANEL_STYLES["telemetry"])
    if layout == "focus" and count > 5:
        width, columns = 410, 2
    if layout == "minimal":
        columns = min(columns, count)
        width = 135 * columns - 16
    else:
        columns = min(columns, count)
    rows = (count + columns - 1) // columns
    available = SIZE - PANEL_MARGIN * 2
    scale = min(PANEL_SIZES.get(size, 1), available / width, available / (height * rows + 18 * header + 12))
    width = round(width * scale)
    height = round(height * scale)
    gap = round(10 * scale)
    padding = round(12 * scale)
    card_gap = gap if layout in {"glass", "focus", "split"} else 0
    header_height = round(27 * scale) if header else 0
    panel_height = rows * height + (rows - 1) * card_gap + header_height
    vertical, horizontal = (default if position == "auto" else position).split("-")
    left = {"left": PANEL_MARGIN, "center": (SIZE - width) // 2, "right": SIZE - width - PANEL_MARGIN}[horizontal]
    top = {"top": PANEL_MARGIN, "middle": (SIZE - panel_height) // 2,
           "bottom": SIZE - panel_height - PANEL_MARGIN}[vertical]
    canvas = (left, top, left + width, top + panel_height)
    cells = []
    for index in range(count):
        row, col = divmod(index, columns)
        columns_in_row = min(columns, count - row * columns)
        usable = width - (columns_in_row - 1) * card_gap
        x = left + round(usable * col / columns_in_row) + col * card_gap
        right = left + round(usable * (col + 1) / columns_in_row) + col * card_gap
        y = top + header_height + row * (height + card_gap)
        cells.append((x, y, right, y + height))
    return canvas, tuple(cells), scale, padding, header_height


def _panels(layout, bounds, cells):
    if layout in {"telemetry", "minimal"}:
        return (bounds,)
    if layout == "split":
        return tuple((cells[start][0], cells[start][1], cells[end][2], cells[end][3])
                     for start, end in _rows(cells))
    return cells


def _rows(cells):
    first = 0
    for index in range(1, len(cells)):
        if cells[index][1] != cells[first][1]:
            yield first, index - 1
            first = index
    yield first, len(cells) - 1


@lru_cache(maxsize=128)
def _glass_material(boxes, radius, light):
    mask = Image.new("L", (SIZE, SIZE))
    sheen = Image.new("RGBA", mask.size)
    fill = ImageDraw.Draw(mask)
    highlight = ImageDraw.Draw(sheen)
    stroke = (255, 255, 255, 190 if light else 93)
    edge = (255, 255, 255, 140 if light else 115)
    for left, top, right, bottom in boxes:
        box = (left, top, right - 1, bottom - 1)
        fill.rounded_rectangle(box, radius=radius, fill=255)
        highlight.rounded_rectangle(box, radius=radius, outline=stroke, width=1)
        highlight.line((left + radius, top + 1, right - radius, top + 1), fill=edge)
    return mask, sheen


def _glass_background(image, boxes, palette, layout, scale):
    mask, sheen = _glass_material(boxes, round((18 if layout == "minimal" else 14) * scale), palette.light)
    rectangle = mask.getbbox()
    area = (0, max(0, rectangle[1] - 9), SIZE, min(SIZE, rectangle[3] + 9))
    content = image.crop(area)
    # Downsample the area before blurring so animated themes stay within the frame budget.
    frosted = content.resize((content.width // 3, max(1, content.height // 3)), Image.Resampling.BILINEAR)
    frosted = frosted.filter(ImageFilter.GaussianBlur(1.65))
    tint = (239, 245, 251) if palette.light else (8, 14, 24)
    opacity = 0.56 if palette.light else 0.57
    if layout in {"glass", "minimal"}:
        opacity -= 0.10
    frosted = Image.blend(frosted, Image.new("RGB", frosted.size, tint), opacity)
    image.paste(frosted.resize(content.size, Image.Resampling.BILINEAR), area[:2], mask.crop(area))
    image.paste(sheen, (0, 0), sheen)


def _metric(draw, metric, box, palette, scale, padding, layout):
    x, y, right, bottom = box
    width = right - x - 2 * padding
    label_size = max(10, round(12 * scale))
    value_size = {"telemetry": 27, "glass": 28, "split": 25, "focus": 25, "minimal": 21}[layout]
    value_size = max(16, round(value_size * scale))
    halo = (248, 251, 255, 120) if palette.light else (7, 12, 21, 185)
    _copy(draw, (x + padding, y + round(8 * scale)), metric.label, label_size, palette.text,
          bold=True, width=width, halo=halo)
    value_y = y + round(24 * scale)
    _copy(draw, (x + padding, value_y), metric.value, value_size, metric.color,
          bold=True, width=width, halo=halo)
    if layout != "minimal" and metric.detail:
        _copy(draw, (x + padding, bottom - round(19 * scale)), metric.detail, max(10, round(12 * scale)),
              palette.text, width=width, halo=halo)
    if metric.fraction is not None and layout in {"telemetry", "glass", "split"}:
        bar_y = bottom - round(5 * scale)
        _bar(draw, (x + padding, bar_y, right - padding, bar_y + 2), metric.fraction, metric.color, palette.track)


def render(
    reading: Reading,
    motion: Motion,
    dt: float,
    reduce: bool,
    appearance: str = "dark",
    background: Image.Image | None = None,
    overlay: bool = True,
    now: datetime | None = None,
    notice: str = "",
    accent: str = "",
    layout: str = "telemetry",
    size: str = "balanced",
    position: str = "auto",
    stats: tuple[str, ...] | None = None,
) -> Image.Image:
    if background is None:
        image = _plate(appearance).copy()
    elif background.size == (SIZE, SIZE):
        image = background.copy().convert("RGB")
    else:
        image = ImageOps.fit(background, (SIZE, SIZE), Image.Resampling.LANCZOS).convert("RGB")
    if layout == NO_TELEMETRY or (background is not None and not overlay):
        return image
    selected = LAYOUT_STATS.get(layout, LAYOUT_STATS["telemetry"]) if stats is None else stats
    if not selected:
        return image
    if layout not in PANEL_STYLES:
        layout = "telemetry"

    palette = Palette(appearance, accent)
    metrics = _metrics(selected, layout, reading, motion, dt, reduce, now or datetime.now(), palette)
    header = layout == "telemetry"
    bounds, cells, scale, padding, header_height = _geometry(layout, size, position, len(metrics), header)
    boxes = _panels(layout, bounds, cells)
    _glass_background(image, boxes, palette, layout, scale)
    draw = ImageDraw.Draw(image, "RGBA")
    if header:
        x, y, right, _ = bounds
        light = palette.accent if reading.ok else palette.warn
        center = y + header_height // 2
        draw.ellipse((x + padding, center - 3, x + padding + 6, center + 3), fill=light)
        _copy(draw, (x + padding + 13, center), notice or ("Sensors live" if reading.ok else "Sensors offline"),
              max(10, round(12 * scale)), palette.text, bold=True, anchor="lm", width=right - x - 3 * padding)
        draw.line((x + padding, y + header_height - 1, right - padding, y + header_height - 1),
                  fill=(*palette.text, 45))
    if layout in {"telemetry", "minimal", "split"}:
        for first, end in _rows(cells):
            for index in range(first, end):
                _, y, x, bottom = cells[index]
                x += round(5 * scale) if layout == "split" else 0
                draw.line((x, y + padding, x, bottom - padding), fill=(*palette.text, 42))
    for metric, box in zip(metrics, cells):
        _metric(draw, metric, box, palette, scale, padding, layout)
    return image


def jpeg_bytes(image: Image.Image, quality: int = 74) -> bytes:
    # The panel paints an upright frame with its top on the right of the glass.
    # Park the clock on the left of the JPEG so that turn puts it on top.
    turned = image.transpose(Image.Transpose.ROTATE_90)
    buffer = io.BytesIO()
    turned.save(buffer, "JPEG", quality=quality, subsampling=1)
    return buffer.getvalue()


def animation_jpeg_bytes(image: Image.Image, target_bytes: int) -> bytes:
    """Keep animated LCD frames within the USB budget when possible."""
    turned = image.transpose(Image.Transpose.ROTATE_90)
    for quality in (70, 54, 42, 32, 24):
        buffer = io.BytesIO()
        turned.save(buffer, "JPEG", quality=quality, subsampling=2, optimize=True)
        blob = buffer.getvalue()
        if len(blob) <= target_bytes:
            return blob
    return blob
