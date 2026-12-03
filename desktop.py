"""Navigation, live overview, and the theme studio for Subzero."""

import ctypes
import time
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageTk

from desktop_transition import PageTransition
from desktop_widgets import (
    BG, CARD, DIM, DISPLAY_FONT, FIELD, FONT, HEADER, INK, LINE, MINT, MONO,
    RAISED, SOFT, TEXT, WARN, DisplayPreview, DraftPreview, ScrollView,
    Surface, TabStrip, ThemeArtwork, button, install_button_styles, label, theme_kind,
)
from desktop_overview import HistoryPanel, OverviewMetrics, SensorHistory
from library import ACCENTS, LAYOUT_STATS, LCD_LAYOUTS, LCD_POSITIONS, LCD_SIZES, LCD_STATS, NO_TELEMETRY, Theme
from media import classify


FILTERS = ("All", "Animated", "Presets", "Custom")


class Desktop:
    def __init__(self, root, library, reading, live, refresh_tray, can_hide, quit_app):
        self.root, self.library = root, library
        self.reading, self.live = reading, live
        self.refresh_tray, self.can_hide, self.quit_app = refresh_tray, can_hide, quit_app
        self.preview = DraftPreview(reading)
        self.artwork = ThemeArtwork()
        self.visible = False
        self.worker_running = True
        self.page = None
        self._page_refresh = None
        self.draft = self.saved = self.baseline = None
        self.library_key = None
        self.library_themes = None
        self.library_actions = {}
        self.thumbnail_widgets = []
        self.history = SensorHistory()
        self.page_transition = PageTransition(root)
        self.pages = {}
        self.name = tk.StringVar(root)
        self.appearance = tk.StringVar(root, "dark")
        self.accent = tk.StringVar(root, "Default")
        self.layout = tk.StringVar(root, "telemetry")
        self.panel_size = tk.StringVar(root, "Balanced")
        self.panel_position = tk.StringVar(root, "Layout default")
        self.default_stats = True
        self.search = tk.StringVar(root)
        self.filter = "All"
        root.title("Subzero Display")
        root.configure(bg=BG)
        root.geometry("1200x770")
        root.minsize(920, 620)
        root.protocol("WM_DELETE_WINDOW", self.hide)
        self._style()
        self._build_chrome()
        self._build_overview()
        self._build_library()
        self._build_studio()
        self.navigate("Overview")
        self.name.trace_add("write", lambda *_args: self._update_studio_actions())
        self.search.trace_add("write", lambda *_args: self._refresh_library())
        root.bind("<Control-n>", lambda _event: self.create_theme())
        root.bind("<Control-s>", self._shortcut_save)
        root.bind("<Control-f>", self._shortcut_search)
        for index, page in enumerate(("Overview", "Library", "Studio"), 1):
            root.bind(f"<Alt-Key-{index}>", lambda _event, selected=page: self.navigate(selected))
        root.bind("<MouseWheel>", lambda event: self.pages[self.page].wheel(event))

    def _style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        install_button_styles(self.root, style)
        # The branded header controls selection; Tk owns the single visible pane.
        style.layout("Subzero.TNotebook", [("Notebook.client", {"sticky": "nsew"})])
        style.layout("Subzero.TNotebook.Tab", [])
        style.configure("Subzero.TNotebook", borderwidth=0, padding=0, tabmargins=0, background=BG,
                        bordercolor=BG, lightcolor=BG, darkcolor=BG)
        style.configure("Subzero.TEntry", fieldbackground=FIELD, foreground=TEXT, insertcolor=TEXT,
                        bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD, padding=(10, 8))
        style.map("Subzero.TEntry", bordercolor=[("focus", MINT)])
        style.configure("Subzero.TCombobox", fieldbackground=FIELD, background=FIELD, foreground=TEXT,
                        arrowcolor=SOFT, bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD, padding=(8, 5))
        style.map("Subzero.TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("disabled", DIM)])
        style.configure("Subzero.Vertical.TScrollbar", background=RAISED, troughcolor=BG,
                        arrowcolor=SOFT, bordercolor=BG, lightcolor=RAISED, darkcolor=RAISED)

    def _build_chrome(self):
        header = tk.Frame(self.root, bg=HEADER, height=64)
        header.pack(fill="x")
        header.pack_propagate(False)
        brand = tk.Frame(header, bg=HEADER)
        brand.pack(side="left", padx=(27, 32))
        mark = tk.Canvas(brand, width=29, height=29, bg=HEADER, highlightthickness=0)
        mark.pack(side="left", padx=(0, 9), pady=17)
        mark.create_oval(2, 2, 27, 27, outline=MINT, width=2)
        mark.create_oval(10, 10, 19, 19, fill=MINT, outline="")
        label(brand, "SUBZERO", 16, family=DISPLAY_FONT, bold=True).pack(side="left")
        self.tabs = TabStrip(header, ("Overview", "Library", "Studio"), self.navigate)
        self.tabs.place(relx=0.5, rely=0.5, anchor="center")
        self.connection = label(header, "○  Connecting", 9, fg=SOFT, bold=True)
        self.connection.pack(side="right", padx=27, pady=19)
        tk.Frame(self.root, bg=LINE, height=1).pack(fill="x")
        self.container = ttk.Notebook(self.root, style="Subzero.TNotebook", takefocus=False)
        self.container.pack(fill="both", expand=True)
        icon = Image.new("RGBA", (48, 48), BG)
        draw = ImageDraw.Draw(icon)
        draw.ellipse((6, 6, 42, 42), outline=MINT, width=3)
        draw.ellipse((17, 17, 31, 31), fill=MINT)
        self.window_icon = ImageTk.PhotoImage(icon, master=self.root)
        self.root.iconphoto(True, self.window_icon)

    def _make_page(self, name):
        view = ScrollView(self.container)
        self.container.add(view)
        self.pages[name] = view
        wrap = tk.Frame(view.body, bg=BG)
        wrap.pack(fill="both", expand=True, padx=28, pady=(20, 24))
        return wrap

    def _heading(self, parent, title, caption):
        bar = tk.Frame(parent, bg=BG)
        bar.pack(fill="x", pady=(0, 15))
        copy = tk.Frame(bar, bg=BG)
        copy.pack(side="left")
        label(copy, title, 31, family=DISPLAY_FONT).pack(anchor="w")
        label(copy, caption, 10, fg=SOFT).pack(anchor="w", pady=(3, 0))
        return bar

    def _build_overview(self):
        wrap = self._make_page("Overview")
        top = self._heading(wrap, "System overview", "Live telemetry and cooler display")
        self.reading_status = label(top, "○  Connecting to sensors", 10, fg=SOFT, bold=True)
        self.reading_status.pack(side="right", pady=(14, 0))

        summary = tk.Frame(wrap, bg=BG)
        summary.pack(fill="x", pady=(0, 14))
        self.metrics = OverviewMetrics(summary)

        grid = tk.Frame(wrap, bg=BG)
        grid.pack(fill="x")
        grid.grid_columnconfigure(0, weight=1, minsize=515)
        grid.grid_columnconfigure(1, minsize=286)
        self.history_panel = HistoryPanel(grid, self.history)
        self.history_panel.tile.grid(row=0, column=0, sticky="nsew", padx=(0, 14))

        device = Surface(grid, height=400, inset=17)
        device.grid(row=0, column=1, sticky="nsew")
        body = device.body
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)
        header = tk.Frame(body, bg=CARD)
        header.grid(row=0, column=0, sticky="ew")
        label(header, "LCD output", 15, bold=True).pack(side="left")
        label(header, "480 × 480", 9, family=MONO, fg=DIM).pack(side="right")
        self.overview_preview = DisplayPreview(body, size=250)
        self.overview_preview.grid(row=1, column=0, sticky="nsew", pady=(7, 7))
        self.active_name = label(body, "", 13, bold=True)
        self.active_name.grid(row=2, column=0, sticky="w")
        self.output_status = label(body, "Preparing display…", 9, fg=SOFT)
        self.output_status.grid(row=3, column=0, sticky="w", pady=(1, 8))
        self.edit_theme_button = button(body, "Edit active theme", self.edit_active, variant="secondary")
        self.edit_theme_button.grid(row=4, column=0, sticky="ew")


    def _build_library(self):
        wrap = self._make_page("Library")
        top = self._heading(wrap, "Theme library", "Browse, edit, and apply looks for your cooler.")
        button(top, "+  New theme", self.create_theme, variant="primary").pack(side="right", pady=(12, 0))
        toolbar = tk.Frame(wrap, bg=BG)
        toolbar.pack(fill="x", pady=(0, 14))
        self.filter_buttons = {}
        for filter_name in FILTERS:
            control = button(toolbar, filter_name, lambda value=filter_name: self._set_filter(value), variant="segment")
            control.pack(side="left", padx=(0, 6))
            self.filter_buttons[filter_name] = control
        self.search_box = ttk.Entry(toolbar, textvariable=self.search, style="Subzero.TEntry",
                                   width=23, font=(FONT, 10))
        self.search_box.pack(side="right")
        label(toolbar, "Search", 9, fg=SOFT).pack(side="right", padx=(0, 8))
        self.library_grid = tk.Frame(wrap, bg=BG)
        self.library_grid.pack(fill="x")
        for col in range(3):
            self.library_grid.grid_columnconfigure(col, weight=1, uniform="themes")
        self.library_note = label(wrap, "", 10, fg=SOFT)
        self.library_note.pack(anchor="w", pady=(10, 0))
        self._set_filter("All")

    def _build_studio(self):
        wrap = self._make_page("Studio")
        top = self._heading(wrap, "Theme studio", "Edit a draft, preview it, and send it to the LCD when ready.")
        self.draft_status = label(top, "", 9, fg=SOFT, bold=True)
        self.draft_status.pack(side="right", pady=(15, 0))
        grid = tk.Frame(wrap, bg=BG)
        grid.pack(fill="x")
        grid.grid_columnconfigure(0, weight=4, minsize=360)
        grid.grid_columnconfigure(1, weight=5, minsize=410)
        form = Surface(grid, height=850, inset=18)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        body = form.body
        label(body, "Theme settings", 15, bold=True).pack(anchor="w", pady=(0, 10))
        label(body, "Name", 10, fg=SOFT, bold=True).pack(anchor="w")
        self.name_box = ttk.Entry(body, textvariable=self.name, style="Subzero.TEntry", font=(FONT, 11))
        self.name_box.pack(fill="x", pady=(3, 10))
        label(body, "Appearance", 10, fg=SOFT, bold=True).pack(anchor="w")
        choices = tk.Frame(body, bg=CARD)
        choices.pack(fill="x", pady=(4, 11))
        self.appearance_buttons = {}
        for mode in ("dark", "light"):
            control = button(choices, mode.title(), lambda value=mode: self._set_appearance(value), variant="secondary")
            control.pack(side="left", expand=True, fill="x", padx=(0, 6) if mode == "dark" else 0)
            self.appearance_buttons[mode] = control
        label(body, "LCD layout", 10, fg=SOFT, bold=True).pack(anchor="w")
        layouts = tk.Frame(body, bg=CARD)
        layouts.pack(fill="x", pady=(4, 11))
        self.layout_buttons = {}
        for index, (name, layout) in enumerate(LCD_LAYOUTS.items()):
            control = button(layouts, name, lambda value=layout: self._set_layout(value), variant="segment")
            column = index % 2
            layouts.grid_columnconfigure(column, weight=1, uniform="layouts")
            control.grid(row=index // 2, column=column, sticky="ew", padx=(0, 5) if column == 0 else 0,
                         pady=(0, 4))
            self.layout_buttons[layout] = control
        self._build_panel_controls(body)
        accents = tk.Frame(body, bg=CARD)
        accents.pack(fill="x", pady=(0, 5))
        label(accents, "Accent", 10, fg=SOFT, bold=True).pack(side="left")
        self.accent_label = label(accents, "", 9, fg=SOFT)
        self.accent_label.pack(side="right")
        swatches = tk.Frame(body, bg=CARD)
        swatches.pack(anchor="w", pady=(0, 11))
        self.swatches = {}
        self.swatch_images = []
        for index, (name, color) in enumerate(ACCENTS.items()):
            chip = Image.new("RGBA", (14, 14))
            ImageDraw.Draw(chip).ellipse((2, 2, 11, 11), fill=color or "#bcbcc3")
            photo = ImageTk.PhotoImage(chip, master=self.root)
            self.swatch_images.append(photo)
            control = button(swatches, name, lambda value=name: self._set_accent(value),
                             variant="swatch", image=photo, compound="left")
            control.grid(row=index // 3, column=index % 3, sticky="ew", padx=(0, 5), pady=(0, 4))
            self.swatches[name] = control
        label(body, "Background", 10, fg=SOFT, bold=True).pack(anchor="w")
        self.media_label = label(body, "", 10)
        self.media_label.pack(fill="x", pady=(3, 4))
        media_actions = tk.Frame(body, bg=CARD)
        media_actions.pack(fill="x")
        button(media_actions, "Choose media…", self._choose_media, variant="secondary").pack(side="left")
        self.clear_media = button(media_actions, "Clear", self._clear_media)
        self.clear_media.pack(side="left", padx=5)
        self.form_notice = label(body, "", 9, fg=SOFT, wraplength=290, justify="left")
        self.form_notice.pack(fill="x", pady=(3, 0))
        device = Surface(grid, height=580, inset=21)
        device.grid(row=0, column=1, sticky="new")
        body = device.body
        preview_header = tk.Frame(body, bg=CARD)
        preview_header.pack(fill="x")
        label(preview_header, "Display preview", 15, bold=True).pack(side="left")
        label(preview_header, "480 × 480", 9, family=MONO, fg=DIM).pack(side="right")
        self.studio_preview = DisplayPreview(body, size=316)
        self.studio_preview.pack(fill="both", expand=True, pady=8)
        self.preview_status = label(body, "", 9, fg=SOFT, wraplength=315, justify="left")
        self.preview_status.pack(fill="x", pady=(0, 5))
        studio = self.pages["Studio"]
        footer = tk.Frame(studio, bg=HEADER)
        footer.pack(side="bottom", fill="x", before=studio.viewport)
        tk.Frame(footer, bg=LINE, height=1).pack(fill="x")
        actions = tk.Frame(footer, bg=HEADER)
        actions.pack(fill="x", padx=28, pady=10)
        self.remove_button = button(actions, "Delete theme", self.remove_theme, variant="danger")
        self.remove_button.pack(side="left")
        self.reset_button = button(actions, "Reset draft", self.reset_draft)
        self.reset_button.pack(side="left", padx=(8, 0))
        self.apply_button = button(actions, "Save & apply", self.apply_theme, variant="primary")
        self.apply_button.pack(side="right")
        self.save_button = button(actions, "Save draft", self.save_theme, variant="secondary")
        self.save_button.pack(side="right", padx=(0, 9))

    def _build_panel_controls(self, parent):
        options = tk.Frame(parent, bg=CARD)
        options.pack(fill="x", pady=(0, 12))
        self.panel_selectors = []
        for column, (title, variable, choices) in enumerate((
            ("Size", self.panel_size, LCD_SIZES), ("Position", self.panel_position, LCD_POSITIONS),
        )):
            options.grid_columnconfigure(column, weight=1, uniform="panel-options")
            group = tk.Frame(options, bg=CARD)
            group.grid(row=0, column=column, sticky="ew", padx=(0, 6) if column == 0 else 0)
            label(group, title, 10, fg=SOFT, bold=True).pack(anchor="w")
            select = ttk.Combobox(group, textvariable=variable, values=tuple(choices), state="readonly",
                                  width=12, style="Subzero.TCombobox", font=(FONT, 10))
            select.pack(fill="x", pady=(3, 0))
            select.bind("<<ComboboxSelected>>", lambda _event: self._refresh_draft())
            self.panel_selectors.append(select)
        heading = tk.Frame(parent, bg=CARD)
        heading.pack(fill="x", pady=(0, 4))
        label(heading, "Stats", 10, fg=SOFT, bold=True).pack(side="left")
        self.reset_stats = button(heading, "Use layout defaults", self._reset_stats, variant="quiet")
        self.reset_stats.pack(side="right")
        grid = tk.Frame(parent, bg=CARD)
        grid.pack(fill="x", pady=(0, 11))
        self.stat_buttons = {}
        self.selected_stats = set()
        for index, (title, stat) in enumerate(LCD_STATS.items()):
            column = index % 4
            grid.grid_columnconfigure(column, weight=1, uniform="stats")
            control = button(grid, title, lambda value=stat: self._toggle_stat(value), variant="segment")
            control.grid(row=index // 4, column=column, sticky="ew", padx=(0, 4) if column < 3 else 0, pady=(0, 4))
            self.stat_buttons[stat] = control



    def navigate(self, page, *, animate_tab=False):
        if page == self.page:
            return
        previous = self.page
        previous_view = self.pages.get(previous)
        previous_focus = self.root.focus_get()
        if self.visible and previous_view is not None:
            self.page_transition.cover(previous_view)
        self.container.select(self.pages[page])
        self.page = page
        self.tabs.select(page, animate=animate_tab and self.visible)
        if previous_view is not None and previous_view.contains(previous_focus):
            self.tabs.focus_tab(page)
        if previous == "Studio":
            self.studio_preview.suspend()
        elif previous == "Overview":
            self.overview_preview.suspend()
        self._sync_preview()
        if self._page_refresh is not None:
            self.root.after_cancel(self._page_refresh)
        self._page_refresh = self.root.after_idle(self._refresh_selected_page)
        self.page_transition.reveal(self.pages[page], animate=animate_tab)

    def _refresh_selected_page(self):
        self._page_refresh = None
        if self.page == "Library":
            self._refresh_library()
            self._update_thumbnails()
        elif self.page == "Studio":
            if self.draft is None:
                self._load_draft(Theme("", "Untitled theme", "dashboard"))
            self._tick_studio()

    def show(self):
        self.visible = True
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.root.update_idletasks()
        get_parent = ctypes.windll.user32.GetParent
        get_parent.argtypes = (ctypes.c_void_p,)
        get_parent.restype = ctypes.c_void_p
        hwnd = ctypes.c_void_p(get_parent(self.root.winfo_id()))
        for attribute, value in ((20, 1), (35, 0x181615)):
            data = ctypes.c_uint(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(data), ctypes.sizeof(data))
        self._sync_preview()

    def hide(self):
        if not self.can_hide():
            self.quit_app()
            return
        self.visible = False
        self.page_transition.finish()
        self.tabs.finish()
        self.studio_preview.suspend()
        self.overview_preview.suspend()
        self.root.withdraw()
        self._sync_preview()

    def close(self):
        self.page_transition.finish()
        self.tabs.finish()
        if self._page_refresh is not None:
            self.root.after_cancel(self._page_refresh)
            self._page_refresh = None
        self.preview.close()
        self.artwork.close()

    def worker_stopped(self):
        self.worker_running = False

    def _sync_preview(self):
        if not self.visible:
            self.preview.set(None)
        elif self.page == "Studio":
            self.preview.set(self.draft)
        else:
            self.preview.pause()

    def tick(self):
        reading = self.reading()
        now = time.monotonic()
        self.history.update(reading, now)
        if not self.visible:
            return
        image, shown, connected, display_error = self.live()
        connected = connected and self.worker_running
        status = "●  LCD connected" if connected else "○  LCD offline" if display_error else "○  Connecting"
        self.connection.configure(text=status, fg=MINT if connected else SOFT)
        if self.page == "Overview":
            self._tick_overview(image, shown, connected, reading, now)
        elif self.page == "Studio":
            self._tick_studio()
        else:
            self._refresh_library()
            self._update_thumbnails()

    def _tick_overview(self, image, shown, connected, reading, now):
        active, _ = self.library.snapshot()
        self.active_name.configure(text=self._compact(active.name, 29))
        status = "On the LCD now" if shown == active else "Sending theme…"
        if connected and shown is not None:
            self.overview_preview.update_frame(image, (shown.id, shown.appearance, shown.accent,
                                                       tuple(shown.telemetry_options.values())))
            if self.preview.draft is not None:
                self.preview.pause()
        else:
            status = "Local preview · LCD disconnected"
            if self.preview.draft != active:
                self.preview.set(active)
            latest = self.preview.latest
            if latest is not None and latest[0] == active:
                self.overview_preview.update_frame(latest[1], active.id)
        self.output_status.configure(text=status)
        sensor_status = "●  Sensors live" if reading.ok else "○  Sensors offline" if reading.error else "○  Connecting to sensors"
        self.reading_status.configure(text=sensor_status, fg=MINT if reading.ok else WARN)
        self.metrics.update(reading)
        self.history_panel.update(now)


    def _tick_studio(self):
        last = self.preview.latest
        if last is not None and last[0] == self.draft:
            theme, image, error = last
            key = (theme.path, theme.appearance, theme.accent, tuple(theme.telemetry_options.values()))
            self.studio_preview.update_frame(image, key)
            message = "Draft preview · Changes reach the LCD when applied."
            if error:
                message = self._compact(error, 104)
            elif self.saved == self._current_draft() == self.library.snapshot()[0]:
                message = "Preview of the active LCD theme"
            self.preview_status.configure(text=message, fg=WARN if error else SOFT)
        self._update_studio_actions()

    @staticmethod
    def _compact(text, limit):
        return text if len(text) <= limit else text[:limit - 1] + "…"

    def _set_filter(self, value):
        self.filter = value
        for name, control in self.filter_buttons.items():
            control.select(name == value)
        self._refresh_library()

    def _refresh_library(self):
        active, generation = self.library.snapshot()
        query = self.search.get().strip().casefold()
        state = generation, self.filter, query
        if state == self.library_key:
            return
        filters_changed = self.library_key is None or self.library_key[1:] != state[1:]
        themes = [
            theme for theme in self.library.all_themes()
            if query in theme.name.casefold()
            and (self.filter == "All"
                 or self.filter == "Animated" and theme.animated
                 or self.filter == "Presets" and theme.builtin
                 or self.filter == "Custom" and not theme.builtin)
        ]
        if themes != self.library_themes:
            for widget in self.library_grid.winfo_children():
                widget.destroy()
            self.thumbnail_widgets.clear()
            self.library_actions.clear()
            for index, theme in enumerate(themes):
                column = index % 3
                card = Surface(self.library_grid, height=288, inset=13)
                card.grid(row=index // 3, column=column, sticky="ew", padx=(0, 12) if column < 2 else 0, pady=(0, 12))
                self._build_theme_card(card.body, theme)
            self.library_themes = themes
        for theme_id, (edit, apply) in self.library_actions.items():
            is_active = theme_id == active.id
            if is_active and self.root.focus_get() == apply:
                edit.focus_set()
            apply.configure(text="On LCD" if is_active else "Apply", state="disabled" if is_active else "normal")
        if not themes:
            self.library_grid.pack_forget()
            if query:
                message = "No themes match your search."
            elif self.filter == "Animated":
                message = "No animated themes yet. Use New theme to add a video or GIF."
            else:
                message = "No custom themes yet. Use New theme to create one."
        else:
            if not self.library_grid.winfo_manager():
                self.library_grid.pack(fill="x", before=self.library_note)
            message = f"{len(themes)} {'theme' if len(themes) == 1 else 'themes'}"
        self.library_note.configure(text=message)
        self.library_key = state
        if filters_changed:
            self.pages["Library"].canvas.yview_moveto(0)

    def _build_theme_card(self, parent, theme):
        art = tk.Frame(parent, bg=RAISED, height=157)
        art.pack(fill="x")
        art.pack_propagate(False)
        thumb = label(art, "Loading preview…", 9, fg=DIM)
        thumb.pack(expand=True)
        self.thumbnail_widgets.append((thumb, self.artwork.key(theme), theme))
        caption = tk.Frame(parent, bg=CARD)
        caption.pack(fill="x", pady=(8, 2))
        label(caption, self._compact(theme.name, 23), 12, bold=True).pack(side="left")
        if theme.builtin and theme.path:
            source = "Animated preset" if theme.animated else "Artwork preset"
        else:
            source = theme_kind(theme)
        descriptor = f"{source}  ·  {theme.layout.title() if theme.overlay else 'No telemetry'}"
        label(parent, descriptor, 9, fg=SOFT).pack(anchor="w")
        actions = tk.Frame(parent, bg=CARD)
        actions.pack(fill="x", pady=(9, 0))
        edit = button(actions, "Edit", lambda: self.edit_theme(theme), variant="secondary")
        edit.pack(side="left", fill="x", expand=True)
        apply = button(actions, "Apply", lambda: self._select(theme), variant="primary", width=7)
        apply.pack(side="right", padx=(7, 0))
        self.library_actions[theme.id] = edit, apply

    def _update_thumbnails(self):
        self.artwork.collect()
        canvas = self.pages["Library"].canvas
        top = canvas.winfo_rooty()
        bottom = top + canvas.winfo_height()
        for widget, key, theme in self.thumbnail_widgets:
            if getattr(widget, "preview_photo", None) or not widget.winfo_ismapped():
                continue
            y = widget.winfo_rooty()
            if y + widget.winfo_height() < top - 155 or y > bottom + 155:
                continue
            if key not in self.artwork.cache:
                self.artwork.enqueue(theme, key=key)
                continue
            widget.preview_photo = ImageTk.PhotoImage(self.artwork.cache[key], master=widget)
            widget.configure(image=widget.preview_photo, text="")

    def _select(self, theme):
        try:
            self.library.select(theme.id)
        except OSError as error:
            messagebox.showerror("Could not apply theme", str(error), parent=self.root)
            return False
        self.refresh_tray()
        return True

    def create_theme(self):
        if not self._discard_ok():
            return
        self._load_draft(Theme("", "Untitled theme", "dashboard"))
        self.navigate("Studio")
        self.name_box.focus_set()
        self.name_box.selection_range(0, "end")

    def edit_active(self):
        self.edit_theme(self.library.snapshot()[0])

    def edit_theme(self, theme):
        if self.saved != theme:
            if not self._discard_ok():
                return
            self._load_draft(theme)
        self.navigate("Studio")

    def _load_draft(self, theme):
        self.draft = self.baseline = theme
        self.saved = theme if theme.id else None
        self.name.set(theme.name)
        self.appearance.set(theme.appearance)
        self.accent.set(next(name for name, color in ACCENTS.items() if color == theme.accent))
        self.layout.set(theme.layout)
        self.panel_size.set(next(label for label, value in LCD_SIZES.items() if value == theme.size))
        self.panel_position.set(next(label for label, value in LCD_POSITIONS.items() if value == theme.position))
        self.default_stats = theme.stats is None
        self.selected_stats = set(LAYOUT_STATS.get(theme.layout, ()) if self.default_stats else theme.stats)
        self.form_notice.configure(text="", fg=SOFT)
        self.preview_status.configure(text="Preparing preview…", fg=SOFT)
        self._refresh_draft()

    def _current_draft(self):
        return replace(self.draft, name=self.name.get(), appearance=self.appearance.get(),
                       accent=ACCENTS[self.accent.get()], layout=self.layout.get(),
                       size=LCD_SIZES[self.panel_size.get()], position=LCD_POSITIONS[self.panel_position.get()],
                       stats=None if self.default_stats else tuple(self.selected_stats))

    def _discard_ok(self):
        if self.draft is None or self._current_draft() == self.baseline:
            return True
        return messagebox.askokcancel("Replace draft?", "This theme has unsaved changes.", parent=self.root)

    def _refresh_draft(self):
        self.draft = self._current_draft()
        media = self._compact(Path(self.draft.path).name, 42) if self.draft.path else "Built-in dashboard"
        self.media_label.configure(text=media)
        self.clear_media.configure(state="normal" if self.draft.path else "disabled")
        self.accent_label.configure(text=self.accent.get())
        for mode, control in self.appearance_buttons.items():
            selected = mode == self.appearance.get()
            control.select(selected)
        for name, control in self.swatches.items():
            control.select(name == self.accent.get())
        for layout, control in self.layout_buttons.items():
            control.select(layout == self.layout.get())
        enabled = self.draft.layout != NO_TELEMETRY
        for control in self.panel_selectors:
            control.configure(state="readonly" if enabled else "disabled")
        for stat, control in self.stat_buttons.items():
            control.select(enabled and stat in self.selected_stats)
            control.configure(state="normal" if enabled else "disabled")
        self.reset_stats.configure(state="normal" if enabled and not self.default_stats else "disabled")
        self._sync_preview()
        self._update_studio_actions()

    def _update_studio_actions(self):
        if self.draft is None:
            return
        current = self._current_draft()
        saved = current == self.saved
        changed = current != self.baseline
        preset = self.saved is not None and self.saved.builtin
        active, _ = self.library.snapshot()
        state = "Unsaved changes" if changed else "Built-in preset" if preset else "Saved theme" if saved else "New draft"
        self.draft_status.configure(text=state, fg=WARN if changed else SOFT)
        self.save_button.configure(text="Save theme", state="normal" if not saved else "disabled")
        self.apply_button.configure(text="Apply to LCD" if saved else "Save & apply",
                                    state="disabled" if saved and current.id == active.id else "normal")
        self.remove_button.configure(state="normal" if self.saved and not preset else "disabled")
        self.reset_button.configure(state="normal" if changed else "disabled")

    def _set_appearance(self, value):
        self.appearance.set(value)
        self._refresh_draft()

    def _set_accent(self, value):
        self.accent.set(value)
        self._refresh_draft()

    def _set_layout(self, value):
        self.layout.set(value)
        if self.default_stats:
            self.selected_stats = set(LAYOUT_STATS.get(value, ()))
        self._refresh_draft()

    def _toggle_stat(self, stat):
        self.default_stats = False
        self.selected_stats.symmetric_difference_update((stat,))
        self._refresh_draft()

    def _reset_stats(self):
        self.default_stats = True
        self.selected_stats = set(LAYOUT_STATS.get(self.layout.get(), ()))
        self._refresh_draft()

    def _choose_media(self):
        filename = filedialog.askopenfilename(parent=self.root, title="Choose theme media", filetypes=(
            ("Images, GIFs, and videos", "*.png *.jpg *.jpeg *.webp *.bmp *.gif *.mp4 *.m4v *.webm *.mkv *.mov *.avi"),
            ("All files", "*"),
        ))
        if filename:
            self.draft = replace(self.draft, path=filename, kind=classify(Path(filename)))
            self.form_notice.configure(text="This theme links to the original media file.", fg=SOFT)
            self._refresh_draft()

    def _clear_media(self):
        self.draft = replace(self.draft, path="", kind="dashboard")
        self.form_notice.configure(text="", fg=SOFT)
        self._refresh_draft()

    def _shortcut_save(self, _event):
        if self.page == "Studio" and self.draft is not None and self.save_button["state"] == "normal":
            self.save_theme()
        return "break"

    def _shortcut_search(self, _event):
        self.navigate("Library")
        self.search_box.focus_set()
        return "break"

    def reset_draft(self):
        self._load_draft(self.baseline)

    def save_theme(self, *, activate=False):
        if self.draft is None:
            return
        draft = self._current_draft()
        if draft.path and (self.saved is None or self.saved.path != draft.path):
            latest = self.preview.latest
            if latest is None or latest[0].path != draft.path:
                self.form_notice.configure(text="Wait for the media preview to finish loading.", fg=WARN)
                return
            if latest[2]:
                self.form_notice.configure(text="Choose a media file Subzero can preview.", fg=WARN)
                return
        try:
            saved = self.library.save_theme(draft, activate=activate)
        except (OSError, ValueError) as error:
            self.form_notice.configure(text=self._compact(str(error), 118), fg=WARN)
            return
        self._load_draft(saved)
        self.form_notice.configure(text="Saved and applied." if activate else "Theme saved.", fg=MINT)
        self.refresh_tray()

    def apply_theme(self):
        if self.draft is None:
            return
        if self.saved != self._current_draft():
            self.save_theme(activate=True)
        elif self._select(self.saved):
            self.form_notice.configure(text="Applied to the LCD.", fg=MINT)

    def remove_theme(self):
        if self.saved is None or self.saved.builtin:
            return
        prompt = f"Delete “{self.saved.name}” from the library?"
        if self.saved.id == self.library.snapshot()[0].id:
            prompt += "\n\nThe LCD will switch to the Graphite preset."
        if not messagebox.askyesno("Delete theme?", prompt, parent=self.root):
            return
        try:
            self.library.remove(self.saved.id)
        except OSError as error:
            self.form_notice.configure(text=self._compact(str(error), 118), fg=WARN)
            return
        self.draft = self.saved = self.baseline = None
        self.navigate("Library")
        self.refresh_tray()
        self.library_note.configure(text="Theme deleted.")
