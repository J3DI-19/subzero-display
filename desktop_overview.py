"""Readable sensor history for the desktop overview."""

import math
import time
import tkinter as tk
from collections import deque
from dataclasses import dataclass

from desktop_widgets import CARD, DISPLAY_FONT, FONT, LINE, MINT, MONO, SOFT, TEXT, Surface, button, label


HISTORY_SECONDS = 300
GAP_SECONDS = 3.5
PLOT = "#141719"
GRID = "#30363a"


@dataclass(frozen=True)
class Series:
    label: str
    title: str
    attribute: str
    unit: str
    color: str
    fill: str

    def format(self, value, places=0):
        return f"{value:.{places}f}{self.unit}" if value is not None else "—"


SERIES = (
    Series("CPU", "CPU temperature", "cpu_temp", "°C", MINT, "#202e27"),
    Series("GPU", "GPU temperature", "gpu_temp", "°C", "#cbbdff", "#282439"),
    Series("Memory", "Memory usage", "ram_load", "%", "#a7d5ff", "#1d2b38"),
)


@dataclass(frozen=True)
class Sample:
    monotonic: float
    wall: float
    values: tuple[float | None, ...]


class SensorHistory:
    def __init__(self):
        self.samples = deque(maxlen=1200)
        self.last_reading = None

    def update(self, reading, now, wall=None):
        if reading is self.last_reading:
            return
        self.last_reading = reading
        values = []
        for spec in SERIES:
            number = getattr(reading, spec.attribute) if reading.ok else None
            values.append(number if number is not None and math.isfinite(number) else None)
        self.samples.append(Sample(now, time.time() if wall is None else wall, tuple(values)))
        while self.samples and self.samples[0].monotonic < now - HISTORY_SECONDS:
            self.samples.popleft()

    def window(self, start):
        return [sample for sample in self.samples if sample.monotonic >= start]


def value_ticks(values, percent):
    """Keep a minimum vertical span while leaving room around the visible data."""
    if not values:
        return [0, 25, 50, 75, 100] if percent else [20, 40, 60, 80, 100]
    lowest, highest = min(values), max(values)
    span = max(20, highest - lowest + 6)
    # Quantized steps limit scale changes caused by single-degree fluctuations.
    target = span / 4
    magnitude = 10 ** math.floor(math.log10(target))
    step = next(factor * magnitude for factor in (1, 2, 5, 10) if factor * magnitude >= target)
    if percent:
        step = min(step, 25)
    midpoint = (lowest + highest) / 2
    low_index = math.floor(lowest / step)
    high_index = math.ceil(highest / step)
    intervals = max(4, high_index - low_index)
    floor = min(low_index, max(high_index - intervals, round(midpoint / step - intervals / 2))) * step
    if percent:
        floor = min(max(floor, 0), 100 - step * intervals)
    return [floor + index * step for index in range(intervals + 1)]


class HistoryChart(tk.Canvas):
    """Timestamped plot with gap handling and pointer or keyboard inspection."""

    def __init__(self, parent):
        super().__init__(parent, bg=PLOT, bd=0, highlightthickness=1, highlightbackground=LINE,
                         highlightcolor=MINT, takefocus=True, height=242)
        self.series = SERIES[0]
        self.seconds = 60
        self.samples = []
        self.now = None
        self.points = []
        self.plot = None
        self.cursor_sample = None
        self.pointer = None
        self.bind("<Configure>", lambda _event: self._draw())
        self.bind("<Motion>", self._hover)
        self.bind("<Leave>", self._leave)
        self.bind("<FocusOut>", self._leave)
        for key, delta in (("<Left>", -1), ("<Right>", 1), ("<Home>", -10000), ("<End>", 10000)):
            self.bind(key, lambda _event, step=delta: self._step(step))
        self.bind("<Escape>", self._leave)

    def update_plot(self, samples, series, seconds, now):
        if series != self.series or seconds != self.seconds:
            self.pointer = None
            self.cursor_sample = None
        self.series, self.seconds, self.samples, self.now = series, seconds, samples, now
        self._draw()

    def _draw(self):
        self.delete("all")
        if self.now is None:
            return
        left, right = 57, self.winfo_width() - 24
        top, bottom = 20, self.winfo_height() - 32
        if right - left < 60 or bottom - top < 50:
            return
        self.plot = left, top, right, bottom
        index = SERIES.index(self.series)
        values = [sample.values[index] for sample in self.samples if sample.values[index] is not None]
        marks = value_ticks(values, self.series.unit == "%")
        minimum, maximum = marks[0], marks[-1]
        font = (MONO, 9)

        def y_position(value):
            return bottom - (value - minimum) / (maximum - minimum) * (bottom - top)

        for mark in marks:
            position = y_position(mark)
            self.create_line(left, position, right, position, fill=GRID)
            self.create_text(left - 9, position, text=self.series.format(mark), anchor="e", font=font, fill=SOFT)
        for tick in range(5):
            x = left + (right - left) * tick / 4
            age = self.seconds * (4 - tick) / 4
            caption = "Now" if tick == 4 else f"−{age:g}s" if self.seconds == 60 else f"−{int(age // 60)}:{int(age % 60):02d}"
            self.create_line(x, top, x, bottom, fill=GRID)
            self.create_text(x, bottom + 16, text=caption, font=font, fill=SOFT)

        groups = []
        self.points = []
        segment = []
        prior = None
        for sample in self.samples:
            value = sample.values[index]
            if value is None or (prior is not None and sample.monotonic - prior > GAP_SECONDS):
                if segment:
                    groups.append(segment)
                    segment = []
            prior = sample.monotonic
            if value is None:
                continue
            x = right - (right - left) * max(0, self.now - sample.monotonic) / self.seconds
            x = max(left, min(right, x))
            point = (sample, x, y_position(value))
            segment.append(point)
            self.points.append(point)
        if segment:
            groups.append(segment)
        for group in groups:
            if len(group) == 1:
                _, x, y = group[0]
                self.create_oval(x-2.5, y-2.5, x+2.5, y+2.5, fill=self.series.color, outline="")
                continue
            coordinates = [coordinate for _, x, y in group for coordinate in (x, y)]
            self.create_polygon(coordinates + [group[-1][1], bottom, group[0][1], bottom],
                                fill=self.series.fill, outline="")
            self.create_line(*coordinates, fill=self.series.color, width=2, joinstyle="round")
        if not self.points:
            self.create_text((left + right) / 2, (top + bottom) / 2,
                             text="Waiting for sensor readings", fill=SOFT, font=(FONT, 11))
        self._draw_cursor()

    def _draw_cursor(self):
        self.delete("cursor")
        if not self.points or self.plot is None:
            return
        left, top, right, bottom = self.plot
        if self.pointer is not None:
            pointer_x, pointer_y = self.pointer
            if not (left <= pointer_x <= right and top <= pointer_y <= bottom):
                return
            point = min(self.points, key=lambda item: abs(item[1] - pointer_x))
            tolerance = max(9, (right - left) * 2 / self.seconds)
            if abs(point[1] - pointer_x) > tolerance:
                return
        else:
            point = next((point for point in self.points if point[0] is self.cursor_sample), None)
            if point is None:
                return
        sample, x, y = point
        value = sample.values[SERIES.index(self.series)]
        clock = time.strftime("%H:%M:%S", time.localtime(sample.wall))
        self.create_line(x, top, x, bottom, fill=SOFT, dash=(2, 3), tags="cursor")
        self.create_oval(x - 4, y - 4, x + 4, y + 4, fill=self.series.color, outline=PLOT, tags="cursor")
        box_width, box_height = 88, 47
        box_x = x + 11 if x + 11 + box_width < right else x - box_width - 11
        box_y = max(top + 2, min(bottom - box_height - 2, y - 46))
        self.create_rectangle(box_x, box_y, box_x + box_width, box_y + box_height,
                              fill="#292e32", outline="#56616a", tags="cursor")
        self.create_text(box_x + 9, box_y + 14, text=self.series.format(value, 1), anchor="w",
                         fill=TEXT, font=(FONT, 11, "bold"), tags="cursor")
        self.create_text(box_x + 9, box_y + 34, text=clock, anchor="w",
                         fill=SOFT, font=(MONO, 9), tags="cursor")

    def _hover(self, event):
        self.pointer = event.x, event.y
        self.cursor_sample = None
        self._draw_cursor()

    def _leave(self, _event):
        self.pointer = None
        self.cursor_sample = None
        self._draw_cursor()

    def _step(self, delta):
        if not self.points:
            return "break"
        self.pointer = None
        index = next((index for index, point in enumerate(self.points) if point[0] is self.cursor_sample),
                     len(self.points) - 1 if delta <= 0 else 0)
        if self.cursor_sample is not None or abs(delta) > 1:
            index = max(0, min(len(self.points) - 1, index + delta))
        self.cursor_sample = self.points[index][0]
        self._draw_cursor()
        return "break"


class OverviewMetrics:
    def __init__(self, parent):
        self.metrics = []
        self.last_reading = None
        for index, series in enumerate(SERIES):
            parent.grid_columnconfigure(index, weight=1, uniform="metrics")
            tile = Surface(parent, height=91, inset=12)
            tile.grid(row=0, column=index, sticky="ew", padx=(0, 12) if index < 2 else 0)
            body = tile.body
            label(body, series.title, 10, fg=SOFT, bold=True).grid(row=0, column=0, columnspan=2, sticky="nw")
            value = label(body, "—", 24, fg=series.color, family=DISPLAY_FONT)
            value.grid(row=1, column=0, sticky="w")
            detail = label(body, "", 9, fg=SOFT)
            detail.grid(row=1, column=1, sticky="se", pady=(0, 4))
            body.grid_columnconfigure(1, weight=1)
            self.metrics.append((series, value, detail))

    def update(self, reading):
        if reading is self.last_reading:
            return
        self.last_reading = reading

        def load(value):
            return f"{value:.0f}% load" if reading.ok and value is not None and math.isfinite(value) else ""

        memory = ""
        if reading.ok and reading.ram_used_mb is not None and reading.ram_total_mb:
            memory = f"{reading.ram_used_mb / 1024:.1f} / {reading.ram_total_mb / 1024:.1f} GB"
        for (series, value, detail), description in zip(
            self.metrics, (load(reading.cpu_usage), load(reading.gpu_usage), memory),
        ):
            number = getattr(reading, series.attribute) if reading.ok else None
            value.configure(text=series.format(number) if number is not None and math.isfinite(number) else "—")
            detail.configure(text=description)


class HistoryPanel:
    def __init__(self, parent, history):
        self.history = history
        self.tile = Surface(parent, height=400, inset=16)
        body = self.tile.body
        self.series_index = 0
        self.seconds = 60
        self.last_update = None
        bar = tk.Frame(body, bg=CARD)
        bar.pack(fill="x")
        label(bar, "Sensor history", 15, bold=True).pack(side="left")
        self.ranges = {}
        for seconds, caption in ((300, "5 min"), (60, "1 min")):
            control = button(bar, caption, lambda seconds=seconds: self._set_range(seconds), variant="segment")
            control.pack(side="right", padx=(6, 0))
            self.ranges[seconds] = control

        controls = tk.Frame(body, bg=CARD)
        controls.pack(fill="x", pady=(8, 8))
        self.series_buttons = []
        for index, series in enumerate(SERIES):
            control = button(controls, series.label, lambda index=index: self._set_series(index), variant="segment")
            control.pack(side="left", padx=(0, 6))
            self.series_buttons.append(control)
        self.latest = label(controls, "", 9, fg=SOFT)
        self.latest.pack(side="right")

        self.chart = HistoryChart(body)
        self.chart.pack(fill="both", expand=True)

        footer = tk.Frame(body, bg=CARD)
        footer.pack(fill="x", pady=(8, 0))
        self.summary = label(footer, "", 9, fg=SOFT)
        self.summary.pack(side="left")
        self._set_range(60)

    def _set_range(self, seconds):
        self.seconds = seconds
        for slot, control in self.ranges.items():
            control.select(slot == seconds)
        self._set_series(self.series_index)

    def _set_series(self, index):
        self.series_index = index
        for position, control in enumerate(self.series_buttons):
            control.select(position == index)
        self.last_update = None
        self.update(time.monotonic())

    def update(self, now):
        key = (int(now), self.history.last_reading)
        if self.last_update is not None and key[0] == self.last_update[0] and key[1] is self.last_update[1]:
            return
        self.last_update = key
        series = SERIES[self.series_index]
        samples = self.history.window(now - self.seconds)
        self.chart.update_plot(samples, series, self.seconds, now)
        values = [sample.values[self.series_index] for sample in samples if sample.values[self.series_index] is not None]
        newest = samples[-1] if samples else None
        current = newest.values[self.series_index] if newest and now - newest.monotonic <= GAP_SECONDS else None
        self.latest.configure(text=f"{series.label} now  {series.format(current)}")
        if len(values) >= 2:
            self.summary.configure(text=(f"Low {series.format(min(values))}    "
                                         f"Average {series.format(sum(values) / len(values), 1)}    "
                                         f"Peak {series.format(max(values))}"))
        else:
            self.summary.configure(text="Recording live samples…" if values else "Waiting for sensor data…")
