"""Native UI components, artwork, and preview workers for Subzero."""

import queue
import threading
import time
import tkinter as tk
from functools import lru_cache
from pathlib import Path
from tkinter import ttk

from PIL import Image, ImageColor, ImageDraw, ImageTk

from media import FRAME_S, VIDEO_FRAME_S, Reel, cover
from motion import Motion, animations_enabled, ease_out
from render import render
from sensors import Reading


BG = "#101113"
HEADER = "#151618"
NAV_RAIL = "#1e2224"
CARD = "#191b1e"
RAISED = "#232529"
FIELD = "#27292e"
LINE = "#303237"
TEXT = "#f5f4f1"
SOFT = "#b2b2ba"
DIM = "#909199"
MINT = "#c3f4cb"
INK = "#182d20"
WARN = "#f1b88e"
FONT = "Segoe UI"
DISPLAY_FONT = "Bahnschrift"
MONO = "Cascadia Mono"


class DraftPreview:
    """Decode and render media away from Tk's message loop."""

    def __init__(self, reading):
        self.reading = reading
        self._request = (None, False)
        self.latest = None
        self.changed = threading.Event()
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._run, name="draft-preview", daemon=True)
        self.thread.start()

    @property
    def draft(self):
        theme, paused = self._request
        return None if paused else theme

    def set(self, theme):
        self._update((theme, False))

    def pause(self):
        theme, paused = self._request
        if theme is not None and not paused:
            self._update((theme, True))

    def _update(self, request):
        if request != self._request:
            self._request = request
            self.changed.set()

    def close(self):
        self.stopped.set()
        self.changed.set()
        self.thread.join(timeout=1)

    def _run(self):
        reel = None
        source = None
        then = time.monotonic()
        motion = Motion()
        try:
            while not self.stopped.is_set():
                self.changed.clear()
                draft, paused = self._request
                if paused:
                    if reel is not None and not self.changed.wait(8):
                        reel.close()
                        reel = None
                        source = None
                    self.changed.wait()
                    then = time.monotonic()
                    continue
                now = time.monotonic()
                dt = min(max(0.0, now - then), 1.0)
                then = now
                key = draft.media if draft is not None else None
                if key != source:
                    if reel is not None:
                        reel.close()
                    reel = Reel(*key) if key else None
                    source = key
                    dt = 0.0
                if draft is None:
                    self.latest = None
                    self.changed.wait()
                    continue
                try:
                    background = reel.frame(dt) if reel else None
                    image = render(self.reading(), motion, dt, True, draft.appearance,
                                   background, draft.overlay, accent=draft.accent, **draft.telemetry_options)
                    self.latest = (draft, image, reel.error if reel else "")
                except (OSError, ValueError) as error:
                    self.latest = (draft, None, str(error))
                interval = VIDEO_FRAME_S if draft.video else FRAME_S
                self.changed.wait(max(0, interval - (time.monotonic() - now)))
        finally:
            if reel is not None:
                reel.close()




def label(parent, text="", size=11, *, fg=TEXT, bold=False, family=FONT, **options):
    return tk.Label(parent, text=text, font=(family, size, "bold" if bold else "normal"),
                    bg=parent["bg"], fg=fg, anchor="w", **options)


BUTTONS = {
    "primary": ("#c3f4cb", "#d9fbe0", "#a6dfb1", "#c3f4cb", "#304139", INK),
    "secondary": ("#282b30", "#34383f", "#202227", "#34443b", "#202226", TEXT),
    "quiet": (None, "#2a2d31", "#222529", "#293731", None, SOFT),
    "segment": ("#24262b", "#30333a", "#1c1e23", "#304438", "#212327", SOFT),
    "swatch": ("#24262b", "#30333a", "#1c1e23", "#304438", "#212327", SOFT),
    "danger": (None, "#392829", "#2b1f20", None, None, "#efaaa7"),
}
BUTTON_PADDING = {"segment": (10, 6), "swatch": (6, 5)}
NAV_STEPS = 12


def _mix(first, last, amount):
    a, b = ImageColor.getrgb(first), ImageColor.getrgb(last)
    return "#" + "".join(f"{round(start + (end - start) * amount):02x}" for start, end in zip(a, b))


def _navigation_colors(step):
    amount = step / NAV_STEPS
    return (_mix(NAV_RAIL, "#c3f4cb", amount), _mix("#bac3c0", INK, amount))


def install_button_styles(root, style):
    """Native buttons with reusable, DPI-aware rounded backgrounds."""
    root.button_images = []
    ratio = max(1.0, root.winfo_fpixels("1i") / 96)
    edge = round(11 * ratio)
    size = edge * 2 + 3

    def surface(host, fill, border=None):
        multiplier = 3
        tile = Image.new("RGB", (size * multiplier,) * 2, host)
        if fill or border:
            draw = ImageDraw.Draw(tile)
            draw.rounded_rectangle((2, 2, tile.width - 3, tile.height - 3),
                                   radius=round(8 * ratio) * multiplier, fill=fill or host,
                                   outline=border, width=max(2, round(ratio * multiplier)))
        photo = ImageTk.PhotoImage(tile.resize((size, size), Image.Resampling.LANCZOS), master=root)
        root.button_images.append(photo)
        return photo

    navigation = {}
    for step in range(NAV_STEPS + 1):
        base, ink = _navigation_colors(step)
        hover = _mix(base, "#e0fbdf", 0.09)
        pressed = _mix(base, "#79a989", 0.18)
        navigation[f"nav{step}"] = (base, hover, pressed, base, NAV_RAIL, ink)

    for host in (BG, CARD, HEADER, NAV_RAIL):
        suffix = host.lstrip("#")
        variants = navigation if host == NAV_RAIL else BUTTONS
        for name, (idle, hover, pressed, selected, disabled, foreground) in variants.items():
            style_name = f"{suffix}.{name}.Subzero.TButton"
            element = f"{suffix}.{name}.Subzero.border"
            focus = ("#76998a" if host == NAV_RAIL and foreground != INK else
                     "#42785a" if host == NAV_RAIL else MINT)
            style.element_create(element, "image", surface(host, idle),
                                 ("disabled", surface(host, disabled)),
                                 ("pressed", "focus", surface(host, pressed, focus)),
                                 ("pressed", surface(host, pressed)),
                                 ("selected", "focus", surface(host, selected, focus)),
                                 ("active", "focus", surface(host, hover, focus)),
                                 ("focus", surface(host, idle, focus)),
                                 ("selected", "active", surface(host, _mix(selected or host, hover or host, 0.35))),
                                 ("selected", surface(host, selected)),
                                 ("active", surface(host, hover)), border=edge, padding=0, sticky="nsew")
            style.layout(style_name, [(element, {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [
                    ("Button.label", {"sticky": "nsew"}),
                ]}),
            ]})])
            style.configure(style_name, font=(FONT, 9 if name == "swatch" else 10, "bold"),
                            foreground=foreground, background=host, anchor="center",
                            padding=BUTTON_PADDING.get(name, (14, 8)))
            emphasized = foreground if host == NAV_RAIL else INK if name == "primary" else TEXT
            style.map(style_name, foreground=[("disabled", "#83868b"), ("selected", emphasized),
                                              ("active", emphasized), ("pressed", emphasized)])


class ActionButton(ttk.Button):
    def __init__(self, parent, text, command, variant, **options):
        host = parent["bg"].lstrip("#")
        super().__init__(parent, text=text, command=command, style=f"{host}.{variant}.Subzero.TButton",
                         cursor="hand2", **options)
        self.bind("<Return>", self._invoke_key)

    def _invoke_key(self, _event):
        self.invoke()
        return "break"

    def select(self, selected):
        current = self.instate(("selected",))
        if current != selected:
            self.state(("selected" if selected else "!selected",))


def button(parent, text, command, *, variant="quiet", **options):
    return ActionButton(parent, text, command, variant, **options)


def _tab_icon(page, color, master):
    icon = Image.new("RGBA", (48, 48))
    draw = ImageDraw.Draw(icon)
    if page == "Overview":
        draw.line([(6, 31), (18, 22), (26, 26), (41, 12)], fill=color, width=4, joint="curve")
        draw.line([(6, 39), (42, 39)], fill=color, width=3)
    elif page == "Library":
        for x, y in ((6, 6), (26, 6), (6, 26), (26, 26)):
            draw.rounded_rectangle((x, y, x + 15, y + 15), radius=4, outline=color, width=3)
    else:
        for y, x in ((11, 18), (24, 31), (37, 23)):
            draw.line((6, y, 42, y), fill=color, width=3)
            draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=color)
    return ImageTk.PhotoImage(icon.resize((16, 16), Image.Resampling.LANCZOS), master=master)


class TabStrip(tk.Frame):
    """A compact navigation rail with local, interruptible selection feedback."""

    def __init__(self, parent, pages, navigate):
        self.pages = tuple(pages)
        width = 116 * len(self.pages) + 12
        height = 46
        super().__init__(parent, bg=HEADER, width=width, height=height)
        self.pack_propagate(False)
        self.navigate = navigate
        self.tabs = {}
        self.selected = None
        self.pointer_page = None
        self.job = None
        self.levels = {page: 0 for page in self.pages}
        self.drawn = {}
        self.icons = {}

        rail = Image.new("RGB", (width * 3, height * 3), HEADER)
        ImageDraw.Draw(rail).rounded_rectangle((1, 1, rail.width - 2, rail.height - 2),
                                               radius=42, fill=NAV_RAIL, outline="#343a3a", width=3)
        self.rail_image = ImageTk.PhotoImage(rail.resize((width, height), Image.Resampling.LANCZOS), master=self)
        tk.Label(self, image=self.rail_image, bg=HEADER, borderwidth=0).place(x=0, y=0)

        row = tk.Frame(self, bg=NAV_RAIL)
        row.place(x=6, y=5, width=width - 12, height=height - 10)
        row.grid_rowconfigure(0, weight=1)
        for index, name in enumerate(self.pages):
            self.icons[name] = [_tab_icon(name, _navigation_colors(level)[1], self)
                                for level in range(NAV_STEPS + 1)]
            control = button(row, "  " + name, lambda page=name: self._activate(page), variant="nav0",
                             image=self.icons[name][0], compound="left")
            row.grid_columnconfigure(index, weight=1, uniform="tab")
            control.grid(row=0, column=index, sticky="nsew", padx=2)
            control.bind("<ButtonRelease-1>", lambda _event, page=name: self._pointer_release(page), add="+")
            for key, neighbor in (("<Left>", index - 1), ("<Right>", index + 1),
                                  ("<Home>", 0), ("<End>", len(self.pages) - 1)):
                control.bind(key, lambda _event, n=neighbor: self._move(n))
            self.tabs[name] = control

    def _pointer_release(self, page):
        self.pointer_page = page
        self.after_idle(self._clear_pointer)

    def _clear_pointer(self):
        self.pointer_page = None

    def _activate(self, page):
        self.navigate(page, animate_tab=self.pointer_page == page)
        self.focus_tab(page)

    def _move(self, index):
        page = self.pages[index % len(self.pages)]
        self.navigate(page)
        self.focus_tab(page)
        return "break"

    def focus_tab(self, page):
        self.tabs[page].focus_set()

    def select(self, page, *, animate=False):
        if self.selected == page:
            return
        previous, self.selected = self.selected, page
        if previous is not None:
            self.tabs[previous].select(False)
        self.tabs[page].select(True)
        self._cancel()
        if previous is None or not animate or not animations_enabled():
            self.finish()
            return
        start = self.levels.copy()
        began = None

        def step():
            nonlocal began
            now = time.monotonic()
            if began is None:
                began = now
            elapsed = (now - began) / 0.14
            if elapsed >= 1:
                self.job = None
                self.finish()
                return
            amount = ease_out(elapsed)
            for name, level in start.items():
                target = NAV_STEPS if name == self.selected else 0
                self._paint(name, level + (target - level) * amount)
            self.job = self.after(16, step)

        self.job = self.after(16, step)

    def _paint(self, page, level):
        self.levels[page] = level
        frame = round(level)
        if frame != self.drawn.get(page):
            style = f"{NAV_RAIL.lstrip('#')}.nav{frame}.Subzero.TButton"
            self.tabs[page].configure(style=style, image=self.icons[page][frame])
            self.drawn[page] = frame

    def _cancel(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None

    def finish(self):
        self._cancel()
        for page in self.pages:
            self._paint(page, NAV_STEPS if self.selected == page else 0)


class Surface(tk.Canvas):
    """Rounded visual container with a native widget tree inside."""

    def __init__(self, parent, *, height, fill=CARD, inset=17):
        super().__init__(parent, height=height, width=1, bg=parent["bg"], bd=0, highlightthickness=0)
        self.fill = fill
        self.inset = inset
        self.body = tk.Frame(self, bg=fill)
        self.window = self.create_window(inset, inset, window=self.body, anchor="nw")
        self.bind("<Configure>", self._layout)

    def _layout(self, event):
        width, height = event.width - 1, event.height - 1
        if width < 42 or height < 42:
            return
        radius = 16
        corners = [radius, 1, width-radius, 1, width, 1, width, radius, width, height-radius,
                   width, height, width-radius, height, radius, height, 1, height, 1, height-radius,
                   1, radius, 1, 1]
        self.delete("surface")
        self.create_polygon(*corners, smooth=True, splinesteps=32, fill=self.fill, outline=LINE, tags="surface")
        self.tag_lower("surface")
        self.itemconfigure(self.window, width=width - self.inset*2, height=height - self.inset*2)


class ScrollView(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg=BG)
        self.viewport = tk.Frame(self, bg=BG)
        self.viewport.pack(fill="both", expand=True)
        self.viewport.grid_rowconfigure(0, weight=1)
        self.viewport.grid_columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(self.viewport, bg=BG, bd=0, highlightthickness=0, yscrollincrement=1)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar = ttk.Scrollbar(self.viewport, style="Subzero.Vertical.TScrollbar",
                                       command=self.canvas.yview)
        gutter = self.scrollbar.winfo_reqwidth()
        self.viewport.grid_columnconfigure(1, minsize=gutter)
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.scrollbar.grid_remove()
        self.body = tk.Frame(self.canvas, bg=BG)
        self.window = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.wheel_remainder = 0
        self.wheel_step = self.winfo_fpixels("0.46i")
        self.canvas.configure(yscrollcommand=self._set_scroll)
        self.canvas.bind("<Configure>", lambda event: self.canvas.itemconfigure(self.window, width=event.width))
        self.body.bind("<Configure>", self._content_resized)

    def _content_resized(self, _event):
        bounds = self.canvas.bbox(self.window)
        if bounds is not None:
            self.canvas.configure(scrollregion=bounds)

    def _set_scroll(self, first, last):
        self.scrollbar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            if self.scrollbar.winfo_manager():
                self.scrollbar.grid_remove()
        elif not self.scrollbar.winfo_manager():
            self.scrollbar.grid()

    def contains(self, widget):
        while widget is not None:
            if widget is self:
                return True
            widget = widget.master
        return False

    def wheel(self, event):
        first, last = self.canvas.yview()
        if first <= 0 and last >= 1:
            return
        under_pointer = self.winfo_containing(event.x_root, event.y_root)
        if not self.contains(under_pointer):
            return
        self.wheel_remainder -= event.delta * self.wheel_step / 120
        pixels = int(self.wheel_remainder)
        self.wheel_remainder -= pixels
        if pixels:
            self.canvas.yview_scroll(pixels, "units")
        return "break"


@lru_cache(maxsize=12)
def device_shell(size, bg):
    """Render the square cooler bezel with a full, unmasked LCD opening."""
    total = size * 2
    image = Image.new("RGB", (total, total), bg)
    draw = ImageDraw.Draw(image)
    rim = max(6, round(total * 0.024))
    outer = (0, 0, total - 1, total - 1)
    draw.rounded_rectangle(outer, radius=rim, fill="#0d0f12", outline="#41444b", width=2)
    draw.rounded_rectangle((3, 3, total - 4, total - 4), radius=max(2, rim - 3),
                           outline="#2e3137", width=2)
    return image, rim


def device_image(source, size, bg):
    shell, rim = device_shell(size, bg)
    tile = shell.copy()
    opening = tile.width - 2 * rim
    tile.paste(source.resize((opening, opening), Image.Resampling.LANCZOS), (rim, rim))
    return tile.resize((size, size), Image.Resampling.LANCZOS)


class DisplayPreview(tk.Canvas):
    def __init__(self, parent, size=300):
        super().__init__(parent, bg=parent["bg"], bd=0, highlightthickness=0, width=size, height=size)
        self.max_size = size
        self.image = None
        self.scene = None
        self.frame = None
        self.photo = None
        self.transition = None
        self.job = None
        self.caption = self.create_text(0, 0, text="Preparing display preview…", fill=SOFT, font=(FONT, 10))
        self.picture = self.create_image(0, 0)
        self.bind("<Configure>", self._resize)

    def _resize(self, event):
        for item in (self.caption, self.picture):
            self.coords(item, event.width // 2, event.height // 2)
        if self.image is not None:
            self._set_target()

    def update_frame(self, image, scene):
        if image is None or image is self.image:
            return
        if scene != self.scene and self.frame is not None and animations_enabled():
            self.transition = self.frame, time.monotonic()
        self.image, self.scene = image, scene
        self._set_target()

    def _set_target(self):
        size = max(64, min(self.winfo_width() - 4, self.winfo_height() - 4, self.max_size))
        self.target = device_image(self.image, size, self["bg"])
        if self.transition is not None and self.target.size != self.transition[0].size:
            self.transition = None
        if self.job is None:
            self._paint()

    def suspend(self):
        if self.job is None and self.transition is None:
            return
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        self.transition = None
        self.image = None

    def _paint(self):
        self.job = None
        self.frame = self.target
        if self.transition is not None:
            previous, start = self.transition
            progress = (time.monotonic() - start) / 0.2
            if progress < 1:
                self.frame = Image.blend(previous, self.target, ease_out(progress))
                self.job = self.after(16, self._paint)
            else:
                self.transition = None
        self.photo = ImageTk.PhotoImage(self.frame, master=self)
        self.itemconfigure(self.picture, image=self.photo)
        self.itemconfigure(self.caption, state="hidden")


def theme_kind(theme):
    return {"builtin": "Preset", "dashboard": "Dashboard", "image": "Image",
            "gif": "Animated image", "video": "Video"}.get(theme.kind, "Theme")


class ThemeArtwork:
    """Prepare library thumbnails on one worker and keep Tk images on the UI thread."""

    def __init__(self):
        self.pending = set()
        self.cache = {}
        self.jobs = queue.Queue()
        self.results = queue.Queue()
        self.worker = threading.Thread(target=self._work, name="theme-artwork", daemon=True)
        self.worker.start()

    @staticmethod
    def key(theme):
        try:
            version = Path(theme.path).stat().st_mtime_ns if theme.path else None
        except OSError:
            version = None
        return theme.kind, theme.path, theme.appearance, theme.accent, tuple(theme.telemetry_options.values()), version

    def enqueue(self, theme, *, key):
        if key not in self.pending and key not in self.cache:
            self.pending.add(key)
            self.jobs.put((key, theme))

    def collect(self):
        while not self.results.empty():
            key, image = self.results.get_nowait()
            self.pending.discard(key)
            if len(self.cache) >= 96:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = image

    def _work(self):
        while True:
            task = self.jobs.get()
            if task is None:
                return
            key, theme = task
            background = None
            try:
                if theme.video:
                    reel = Reel("video", theme.path)
                    try:
                        background = reel.frame(0)
                    finally:
                        reel.close()
                elif theme.path:
                    with Image.open(theme.path) as source:
                        background = cover(source)
                image = render(Reading(ok=True), Motion(), 0, True, theme.appearance,
                               background, theme.overlay, accent=theme.accent, **theme.telemetry_options)
            except (OSError, ValueError):
                image = render(Reading(ok=True), Motion(), 0, True, theme.appearance,
                               accent=theme.accent, **theme.telemetry_options)
            self.results.put((key, device_image(image, 144, RAISED)))

    def close(self):
        while not self.jobs.empty():
            try:
                self.jobs.get_nowait()
            except queue.Empty:
                break
        self.jobs.put(None)
