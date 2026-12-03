"""Built-in and custom themes for the cooler display."""

import json
import threading
import uuid
from dataclasses import dataclass, asdict, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "themes.json"
PRESET_ART = ROOT / "assets" / "lcd"
MOTION_ART = PRESET_ART / "motion"

DARK = "builtin-dark"
LIGHT = "builtin-light"
VIDEO_SUFFIXES = {".mp4", ".m4v", ".webm", ".mkv", ".mov", ".avi"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
ACCENTS = {
    "Default": "", "Glacier": "#6ed6ff", "Mint": "#75ead1", "Orchid": "#c9a8ff", "Ember": "#ffa579",
    "Jade": "#55e5a6", "Rose": "#ff9fbc", "Gold": "#f4d26a", "Cobalt": "#91aaff",
    "Crimson": "#ff576a", "Violet": "#b78cff", "Cyan": "#42e4f2", "Pearl": "#f2f6ff", "Verdant": "#84eb72",
}
NO_TELEMETRY = "none"
LCD_LAYOUTS = {"Telemetry": "telemetry", "Split": "split", "Focus": "focus",
               "Glass": "glass", "Minimal": "minimal", "None": NO_TELEMETRY}
LCD_SIZES = {"Compact": "compact", "Balanced": "balanced", "Large": "large"}
LCD_POSITIONS = {"Layout default": "auto", **{
    f"{vertical} {horizontal}": f"{vertical.lower()}-{horizontal.lower()}"
    for vertical in ("Top", "Middle", "Bottom") for horizontal in ("left", "center", "right")
}}
LCD_STATS = {"Clock": "clock", "CPU": "cpu", "GPU": "gpu", "Memory": "ram",
             "Cooling": "cooling", "Network": "network", "Storage": "storage", "VRAM": "vram"}
LAYOUT_STATS = {
    "telemetry": ("clock", "cpu", "gpu", "ram", "cooling", "network", "storage", "vram"),
    "glass": ("clock", "cpu", "gpu", "ram", "cooling"),
    "split": ("cpu", "gpu", "ram"),
    "focus": ("clock", "cpu", "gpu", "cooling"),
    "minimal": ("cpu", "gpu"),
}
TELEMETRY_FIELDS = ("layout", "size", "position", "stats")


def normalize_stats(value):
    if not isinstance(value, (list, tuple)):
        return None
    return tuple(stat for stat in LCD_STATS.values() if stat in value)


@dataclass
class Theme:
    id: str
    name: str
    kind: str
    path: str = ""
    appearance: str = "dark"
    overlay: bool = True
    accent: str = ""
    layout: str = "telemetry"
    size: str = "balanced"
    position: str = "auto"
    stats: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        # Keep the legacy field in exported settings for older releases.
        self.overlay = self.layout != NO_TELEMETRY
        if self.size not in LCD_SIZES.values():
            self.size = "balanced"
        if self.position not in LCD_POSITIONS.values():
            self.position = "auto"
        self.stats = normalize_stats(self.stats)

    @property
    def telemetry_options(self) -> dict:
        return {field: getattr(self, field) for field in TELEMETRY_FIELDS}

    @property
    def builtin(self) -> bool:
        return self.kind == "builtin"

    @property
    def media(self) -> tuple[str, str] | None:
        if not self.path:
            return None
        kind = self.kind
        if self.builtin:
            kind = "video" if self.video else "gif" if Path(self.path).suffix.lower() == ".gif" else "image"
        return kind, self.path

    @property
    def video(self) -> bool:
        return bool(self.path) and (
            self.kind == "video" or self.builtin and Path(self.path).suffix.lower() in VIDEO_SUFFIXES
        )

    @property
    def animated(self) -> bool:
        return self.media is not None and self.media[0] in {"video", "gif"}


def _builtins() -> list[Theme]:
    presets = [
        Theme("builtin-camellya", "Camellya", "builtin", str(MOTION_ART / "camellya.mp4"),
              accent=ACCENTS["Rose"], layout=NO_TELEMETRY),
        Theme("builtin-neon-velvet", "Neon Velvet", "builtin", str(MOTION_ART / "neon-velvet.mp4"),
              accent=ACCENTS["Orchid"], layout=NO_TELEMETRY),
        Theme("builtin-sung-jinwoo", "Sung Jinwoo", "builtin", str(MOTION_ART / "sung-jinwoo.mp4"),
              accent=ACCENTS["Orchid"], layout=NO_TELEMETRY),
        Theme("builtin-jinwoo-master-of-shadows", "Jinwoo · Master of Shadows", "builtin",
              str(MOTION_ART / "jinwoo-master-of-shadows.mp4"), accent=ACCENTS["Glacier"],
              layout=NO_TELEMETRY),
        Theme("builtin-ken-kaneki", "Ken Kaneki", "builtin", str(MOTION_ART / "ken-kaneki.mp4"),
              accent=ACCENTS["Rose"], layout=NO_TELEMETRY),
        Theme("builtin-kaneki-black-reaper", "Kaneki · Black Reaper", "builtin",
              str(MOTION_ART / "kaneki-black-reaper.mp4"), accent=ACCENTS["Rose"],
              layout=NO_TELEMETRY),
        Theme("builtin-anos-necron-twins", "Anos & the Necron Twins", "builtin",
              str(MOTION_ART / "anos-necron-twins.mp4"), accent=ACCENTS["Gold"],
              layout=NO_TELEMETRY),
        Theme("builtin-yor-forger", "Yor Forger", "builtin", str(MOTION_ART / "yor-forger.mp4"),
              accent=ACCENTS["Gold"], layout=NO_TELEMETRY),
        Theme("builtin-fubuki", "Fubuki", "builtin", str(MOTION_ART / "fubuki.mp4"),
              accent=ACCENTS["Jade"], layout=NO_TELEMETRY),
        Theme("builtin-makima", "Makima", "builtin", str(MOTION_ART / "makima.mp4"),
              accent=ACCENTS["Ember"], layout=NO_TELEMETRY),
        Theme("builtin-canyon-of-fire", "Canyon of Fire", "builtin", str(MOTION_ART / "canyon-of-fire.mp4"),
              accent=ACCENTS["Ember"], layout=NO_TELEMETRY),
        Theme("builtin-abyssal-bloom", "Abyssal Bloom", "builtin", str(MOTION_ART / "abyssal-bloom.mp4"),
              accent=ACCENTS["Cobalt"], layout=NO_TELEMETRY),
        Theme("builtin-southern-lights", "Southern Lights", "builtin", str(MOTION_ART / "southern-lights.mp4"),
              accent=ACCENTS["Rose"], layout=NO_TELEMETRY),
        Theme("builtin-pixel-night-city", "Pixel Night City", "builtin", str(MOTION_ART / "pixel-night-city.mp4"),
              accent=ACCENTS["Orchid"], layout=NO_TELEMETRY),
        Theme("builtin-skyline-r32", "Skyline R32", "builtin", str(MOTION_ART / "skyline-r32.mp4"),
              accent=ACCENTS["Ember"], layout=NO_TELEMETRY),
        Theme("builtin-event-horizon", "Event Horizon", "builtin", str(MOTION_ART / "event-horizon.mp4"),
              accent=ACCENTS["Gold"], layout=NO_TELEMETRY),
        Theme("builtin-frieren-quiet-ripples", "Frieren · Quiet Ripples", "builtin",
              str(MOTION_ART / "frieren-quiet-ripples.mp4"), accent=ACCENTS["Glacier"],
              layout=NO_TELEMETRY),
        Theme("builtin-crimson-yor", "Crimson · Yor Forger", "builtin", str(MOTION_ART / "crimson-yor.mp4"),
              accent=ACCENTS["Crimson"], layout=NO_TELEMETRY),
        Theme("builtin-crimson-moon", "Crimson · Blood Moon", "builtin", str(MOTION_ART / "crimson-moon.mp4"),
              accent=ACCENTS["Crimson"], layout=NO_TELEMETRY),
        Theme("builtin-violet-raiden", "Violet · Raiden", "builtin", str(MOTION_ART / "violet-raiden.mp4"),
              accent=ACCENTS["Violet"], layout=NO_TELEMETRY),
        Theme("builtin-violet-nebula", "Violet · Nebula", "builtin", str(MOTION_ART / "violet-nebula.mp4"),
              accent=ACCENTS["Violet"], layout=NO_TELEMETRY),
        Theme("builtin-cyan-makima", "Cyan · Poolside Makima", "builtin", str(MOTION_ART / "cyan-makima.mp4"),
              accent=ACCENTS["Cyan"], layout=NO_TELEMETRY),
        Theme("builtin-cyan-ocean", "Cyan · Ocean Reef", "builtin", str(MOTION_ART / "cyan-ocean.mp4"),
              accent=ACCENTS["Cyan"], layout=NO_TELEMETRY),
        Theme("builtin-pearl-portrait", "White · Pearl Portrait", "builtin", str(MOTION_ART / "pearl-portrait.mp4"),
              accent=ACCENTS["Pearl"], layout=NO_TELEMETRY),
        Theme("builtin-white-summit", "White · Alpine Mirror", "builtin", str(MOTION_ART / "white-summit.mp4"),
              accent=ACCENTS["Pearl"], layout=NO_TELEMETRY),
        Theme("builtin-jade-tsunade", "Green · Tsunade", "builtin", str(MOTION_ART / "jade-tsunade.mp4"),
              accent=ACCENTS["Verdant"], layout=NO_TELEMETRY),
        Theme("builtin-green-field", "Green · Windblown Field", "builtin", str(MOTION_ART / "green-field.mp4"),
              accent=ACCENTS["Verdant"], layout=NO_TELEMETRY),
        Theme("builtin-jade-basin", "Jade Basin", "builtin", str(PRESET_ART / "jade-basin.jpg"),
              accent=ACCENTS["Jade"], layout="glass"),
        Theme("builtin-tideline", "Tideline", "builtin", str(PRESET_ART / "tideline.jpg"),
              accent=ACCENTS["Cobalt"], layout="glass"),
        Theme("builtin-glacier", "Glacier", "builtin", str(PRESET_ART / "glacier.jpg"),
              accent=ACCENTS["Glacier"], layout="split"),
        Theme("builtin-caldera", "Caldera", "builtin", str(PRESET_ART / "caldera.jpg"),
              accent=ACCENTS["Ember"], layout="focus"),
        Theme("builtin-violet-dusk", "Violet Dusk", "builtin", str(PRESET_ART / "violet-dusk.jpg"),
              accent=ACCENTS["Orchid"], layout="split"),
        Theme(DARK, "Graphite", "builtin"),
        Theme(LIGHT, "Porcelain", "builtin", appearance="light"),
    ]
    return [theme for theme in presets if not theme.path or Path(theme.path).is_file()]


class Library:
    def __init__(self, path: Path = CONFIG_PATH) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.themes: list[Theme] = _builtins()
        self.active_id = DARK
        self.generation = 0
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.save()
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return
        if not isinstance(raw, dict):
            return
        items = raw.get("themes")
        if not isinstance(items, list):
            return
        custom = []
        presets = _builtins()
        overrides = raw.get("preset_overrides")
        if isinstance(overrides, dict):
            for preset in presets:
                edits = overrides.get(preset.id)
                if not isinstance(edits, dict):
                    continue
                name = edits.get("name")
                if isinstance(name, str) and 1 <= len(name.strip()) <= 40:
                    preset.name = name.strip()
                path = edits.get("path")
                if isinstance(path, str):
                    preset.path = path
                appearance = edits.get("appearance")
                if appearance in ("dark", "light"):
                    preset.appearance = appearance
                accent = edits.get("accent")
                if accent in ACCENTS.values():
                    preset.accent = accent
                layout = edits.get("layout")
                if layout in LCD_LAYOUTS.values():
                    preset.layout = layout
                    preset.overlay = layout != NO_TELEMETRY
                if edits.get("size") in LCD_SIZES.values():
                    preset.size = edits["size"]
                if edits.get("position") in LCD_POSITIONS.values():
                    preset.position = edits["position"]
                if "stats" in edits:
                    preset.stats = normalize_stats(edits["stats"])
        known_ids = {preset.id for preset in presets}
        for item in items:
            if not isinstance(item, dict) or item.get("kind") == "builtin":
                continue
            path = item.get("path", "")
            kind = item.get("kind") or "image"
            if not isinstance(path, str) or (not path and kind != "dashboard"):
                continue
            theme_id = str(item.get("id") or uuid.uuid4().hex[:8])
            if theme_id in known_ids:
                continue
            known_ids.add(theme_id)
            accent = item.get("accent", "")
            layout = item.get("layout", "telemetry")
            # Older settings used a checkbox to hide stats over artwork.
            if path and not item.get("overlay", True):
                layout = NO_TELEMETRY
            custom.append(
                Theme(
                    id=theme_id,
                    name=str(item.get("name") or "Theme"),
                    kind=str(kind),
                    path=path,
                    appearance="light" if item.get("appearance") == "light" else "dark",
                    accent=accent if accent in ACCENTS.values() else "",
                    layout=layout if layout in LCD_LAYOUTS.values() else "telemetry",
                    size=item.get("size", "balanced"),
                    position=item.get("position", "auto"),
                    stats=item.get("stats"),
                )
            )
        self.themes = presets + custom
        active = str(raw.get("active") or DARK)
        self.active_id = active if active in known_ids else DARK
        self.generation += 1

    def save(self) -> None:
        defaults = {preset.id: preset for preset in _builtins()}
        overrides = {}
        for theme in self.themes:
            default = defaults.get(theme.id)
            if default is None:
                continue
            edits = {field: getattr(theme, field) for field in ("name", "path", "appearance", "accent", *TELEMETRY_FIELDS)
                     if getattr(theme, field) != getattr(default, field)}
            if edits:
                overrides[theme.id] = edits
        payload = {
            "active": self.active_id,
            "themes": [asdict(theme) for theme in self.themes],
        }
        if overrides:
            payload["preset_overrides"] = overrides
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def all_themes(self) -> list[Theme]:
        with self.lock:
            return [Theme(**asdict(theme)) for theme in self.themes]

    def save_theme(self, theme: Theme, *, activate: bool = False) -> Theme:
        name = theme.name.strip()
        if not name or len(name) > 40:
            raise ValueError("Enter a theme name between 1 and 40 characters.")
        preset = any(default.id == theme.id for default in _builtins())
        kinds = {"dashboard", "image", "gif", "video"}
        if preset:
            kinds.add("builtin")
        if theme.appearance not in {"dark", "light"} or theme.kind not in kinds:
            raise ValueError("Choose a valid appearance and background.")
        if theme.accent not in ACCENTS.values():
            raise ValueError("Choose a valid accent color.")
        if theme.layout not in LCD_LAYOUTS.values():
            raise ValueError("Choose a valid LCD layout.")
        if (theme.path or theme.kind not in {"dashboard", "builtin"}) and not Path(theme.path).is_file():
            raise ValueError("Choose a background file that exists.")
        with self.lock:
            theme = replace(theme, id=theme.id or uuid.uuid4().hex, name=name,
                            kind="builtin" if preset else theme.kind)
            old_themes, old_active = self.themes, self.active_id
            self.themes = [theme if existing.id == theme.id else existing for existing in old_themes]
            if not any(existing.id == theme.id for existing in old_themes):
                self.themes.append(theme)
            if activate:
                self.active_id = theme.id
            try:
                self.save()
            except OSError:
                self.themes, self.active_id = old_themes, old_active
                raise
            self.generation += 1
            return Theme(**asdict(theme))

    def snapshot(self) -> tuple[Theme, int]:
        with self.lock:
            theme = next(item for item in self.themes if item.id == self.active_id)
            return Theme(**asdict(theme)), self.generation

    def select(self, theme_id: str) -> None:
        with self.lock:
            if not any(theme.id == theme_id for theme in self.themes):
                return
            if self.active_id == theme_id:
                return
            old_active = self.active_id
            self.active_id = theme_id
            try:
                self.save()
            except OSError:
                self.active_id = old_active
                raise
            self.generation += 1

    def set_overlay(self, enabled: bool) -> None:
        with self.lock:
            theme = self._active()
            if theme.builtin or theme.overlay == enabled:
                return
            old_layout, old_overlay = theme.layout, theme.overlay
            theme.layout = "telemetry" if enabled else NO_TELEMETRY
            theme.overlay = enabled
            try:
                self.save()
            except OSError:
                theme.layout, theme.overlay = old_layout, old_overlay
                raise
            self.generation += 1

    def set_appearance(self, appearance: str) -> None:
        with self.lock:
            theme = self._active()
            if theme.builtin or theme.appearance == appearance:
                return
            theme.appearance = appearance
            self.generation += 1
            self.save()

    def add_media(self, file_path: str, kind: str) -> Theme:
        path = str(Path(file_path))
        with self.lock:
            for theme in self.themes:
                if theme.path == path:
                    if self.active_id != theme.id:
                        self.active_id = theme.id
                        self.generation += 1
                        self.save()
                    return Theme(**asdict(theme))
            name = Path(file_path).stem.strip() or "Theme"
            taken = {theme.name for theme in self.themes}
            unique = name
            suffix = 2
            while unique in taken:
                unique = f"{name} {suffix}"
                suffix += 1
            theme = Theme(
                id=uuid.uuid4().hex[:8],
                name=unique[:40],
                kind=kind,
                path=path,
                appearance="dark",
                overlay=True,
            )
            self.themes.append(theme)
            self.active_id = theme.id
            self.generation += 1
            self.save()
            return Theme(**asdict(theme))

    def remove_active(self) -> None:
        with self.lock:
            self._remove(self.active_id)

    def remove(self, theme_id: str) -> None:
        with self.lock:
            self._remove(theme_id)

    def _remove(self, theme_id: str) -> None:
        old_themes, old_active = self.themes, self.active_id
        self.themes = [item for item in old_themes if item.builtin or item.id != theme_id]
        if len(self.themes) == len(old_themes):
            return
        if self.active_id == theme_id:
            self.active_id = DARK
        try:
            self.save()
        except OSError:
            self.themes, self.active_id = old_themes, old_active
            raise
        self.generation += 1

    def _active(self) -> Theme:
        return next(item for item in self.themes if item.id == self.active_id)
