"""Subzero display dashboard.

Replaces the Karnage window for the cooler LCD. Sensors come from the
Mirabox HWInfoSever service, which keeps running after Karnage is closed.
Frames are drawn on the CPU and sent as a small JPEG over USB HID.

The desktop library includes square presets and custom media themes.
Video is decoded in software so the graphics card stays idle.

    python app.py --preview     write preview.png and preview-light.png
    python app.py --once        push one frame and exit
    python app.py               run until quit from the tray icon
"""

import argparse
import ctypes
import sys
import threading
import time
import traceback
from contextlib import closing
from ctypes import wintypes
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from library import Library, NO_TELEMETRY
from media import FRAME_S, Reel
from motion import Crossfade, Motion, animations_enabled
from panel import Panel
from render import animation_jpeg_bytes, jpeg_bytes, render
from sensors import Reading, SensorLink

ROOT = Path(__file__).resolve().parent
LOG_PATH = ROOT / "display.log"
PREVIEW_PATH = ROOT / "preview.png"
LIGHT_PREVIEW_PATH = ROOT / "preview-light.png"
MUTEX_NAME = "Local\\SubzeroDisplay"
HEARTBEAT_S = 8.0
LCD_ANIMATION_FPS = 15
LCD_ANIMATION_FRAME_S = 1 / LCD_ANIMATION_FPS
# Leave time for the panel's inter-report pacing and post-frame read.
LCD_ANIMATION_JPEG_BYTES = 18 * 1024


def log(message: str) -> None:
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {message}"
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > 262144:
            LOG_PATH.write_text("", encoding="utf-8")
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass
    try:
        print(line, flush=True)
    except Exception:
        pass


class AppInstance:
    def __init__(self) -> None:
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateEventW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
        self.api.CreateEventW.restype = wintypes.HANDLE
        self.api.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
        self.api.CreateMutexW.restype = wintypes.HANDLE
        self.api.SetEvent.argtypes = (wintypes.HANDLE,)
        self.api.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        self.api.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.event = self.api.CreateEventW(None, False, False, MUTEX_NAME + ".Open")
        if not self.event:
            raise ctypes.WinError(ctypes.get_last_error())
        self.mutex = self.api.CreateMutexW(None, False, MUTEX_NAME)
        error = ctypes.get_last_error()
        if not self.mutex:
            self.api.CloseHandle(self.event)
            raise ctypes.WinError(error)
        self.already_running = error == 183

    def show(self) -> None:
        self.api.SetEvent(self.event)

    def show_requested(self) -> bool:
        return self.api.WaitForSingleObject(self.event, 0) == 0

    def close(self) -> None:
        self.api.CloseHandle(self.mutex)
        self.api.CloseHandle(self.event)


def push_frame(panel: Panel, blob: bytes, beat: bool) -> bytes:
    starting = not panel.open_ok
    if starting:
        panel.open()
        panel.wake(100)
        log("display open")
    # Wait for the startup handshake. During playback the normal draw reads
    # collect the keepalive reply without stopping the animation.
    reply = panel.heartbeat(wait_for_reply=starting) if starting or beat else b""
    panel.show_jpeg(blob)
    return reply


class SensorFeed:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reading = Reading()
        self.down = False

    def current(self) -> Reading:
        with self.lock:
            return self.reading


def sensor_loop(stop: threading.Event, feed: SensorFeed) -> None:
    link = SensorLink()
    while not stop.is_set():
        reading = link.poll()
        with feed.lock:
            if reading.ok:
                if feed.down:
                    log("sensors back")
                feed.down = False
                feed.reading = reading
            else:
                if not feed.down:
                    log(f"sensors: {reading.error}")
                feed.down = True
                feed.reading = replace(feed.reading, ok=False, error=reading.error)
        if stop.wait(1.0):
            break
    link.close()


class Stage:
    """One face: the active theme, its media, and the glide toward new numbers."""

    def __init__(self, library: Library) -> None:
        self.library = library
        self.motion = Motion()
        self.fade = Crossfade()
        self.reel: Reel | None = None
        self.theme = library.snapshot()[0]
        self.generation = -1
        self.last_image = None
        self.notice = ""
        self.notice_until = 0.0
        self.reduce = not animations_enabled()
        self.reduce_checked = 0.0

    def close(self) -> None:
        if self.reel is not None:
            self.reel.close()
            self.reel = None

    def frame(self, reading: Reading, dt: float):
        now = time.monotonic()
        if now - self.reduce_checked > 5:
            self.reduce = not animations_enabled()
            self.reduce_checked = now
        theme, generation = self.library.snapshot()
        media_dt = dt
        if generation != self.generation:
            source_changed = self.generation == -1 or theme.media != self.theme.media
            stream_continues = theme.animated and not source_changed
            hides_telemetry = theme.layout == NO_TELEMETRY and self.theme.layout != NO_TELEMETRY
            self.fade.begin(self.last_image, self.reduce or stream_continues or hides_telemetry)
            if source_changed:
                self._use(theme)
                media_dt = 0.0
            if self.generation == -1 or theme.id != self.theme.id:
                self.notice = theme.name
                self.notice_until = now + 2
            self.generation = generation
        background = None
        if self.reel is not None:
            background = self.reel.frame(media_dt)
        if self.reel is not None and self.reel.error:
            notice = self.reel.error
        else:
            notice = self.notice if now < self.notice_until else ""
        image = render(
            reading,
            self.motion,
            dt,
            self.reduce,
            appearance=theme.appearance,
            background=background,
            overlay=theme.overlay,
            notice=notice,
            accent=theme.accent,
            **theme.telemetry_options,
        )
        image = self.fade.apply(image)
        self.last_image = image
        self.theme = theme
        return image

    def _use(self, theme) -> None:
        if self.reel is not None:
            self.reel.close()
            self.reel = None
        if theme.media is not None:
            self.reel = Reel(*theme.media, video_fps=LCD_ANIMATION_FPS)


def run_loop(stop: threading.Event, library: Library, icon=None, feed=None, on_frame=None) -> None:
    panel = Panel()
    feed = feed or SensorFeed()
    threading.Thread(target=sensor_loop, args=(stop, feed), name="sensors", daemon=True).start()
    stage = Stage(library)
    last_beat = 0.0
    last_status = time.monotonic()
    frames = 0
    previous = time.monotonic()
    last_title = None
    try:
        while not stop.is_set():
            started = time.monotonic()
            dt = min(1.0, started - previous)
            previous = started
            interval = FRAME_S
            try:
                image = stage.frame(feed.current(), dt)
                if stage.theme.animated and stage.reel is not None and not stage.reel.error:
                    interval = LCD_ANIMATION_FRAME_S
                    blob = animation_jpeg_bytes(image, LCD_ANIMATION_JPEG_BYTES)
                else:
                    blob = jpeg_bytes(image)
                due = not panel.open_ok or started - last_beat >= HEARTBEAT_S
                reply = push_frame(panel, blob, due)
                if reply and frames == 0:
                    log(f"keepalive reply {reply[:24].hex()}")
                if due:
                    last_beat = time.monotonic()
                frames += 1
                if frames == 1:
                    log(f"frame {int((time.monotonic() - started) * 1000)} ms  jpeg {len(blob)}  {stage.theme.name}")
                if on_frame is not None:
                    on_frame(image, stage.theme, True, "")
                if icon is not None and stage.theme.name != last_title:
                    icon.title = f"Subzero — {stage.theme.name}"
                    last_title = stage.theme.name
                if started - last_status >= 60:
                    span = started - last_status
                    reading = feed.current()
                    cpu_use = "—" if reading.cpu_usage is None else f"{reading.cpu_usage:.0f}%"
                    gpu_use = "—" if reading.gpu_usage is None else f"{reading.gpu_usage:.0f}%"
                    log(
                        f"{stage.theme.name}  cpu {reading.cpu_temp}C {cpu_use}  "
                        f"gpu {reading.gpu_temp}C {gpu_use}  "
                        f"jpeg {len(blob)}  {frames / span:.1f} fps"
                    )
                    frames = 0
                    last_status = started
            except Exception as exc:
                panel.close()
                if on_frame is not None:
                    on_frame(None, stage.theme, False, str(exc))
                log(f"display: {exc}")
                interval = FRAME_S
            remaining = interval - (time.monotonic() - started)
            if stop.wait(max(0.0, remaining)):
                break
    finally:
        stage.close()
        panel.close()
        log("stopped")


def _tray_image():
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((6, 6, 58, 58), fill=(11, 17, 25), outline=(117, 234, 209), width=4)
    draw.ellipse((24, 24, 40, 40), fill=(117, 234, 209))
    return image


def serve(stop: threading.Event, library: Library, instance: AppInstance, background: bool) -> None:
    import tkinter as tk

    from desktop import Desktop

    feed = SensorFeed()
    live = (None, None, False, "")
    open_editor = threading.Event()
    tray_ready = threading.Event()
    tray_failed = threading.Event()
    icon = None

    def update_frame(image, theme, connected, error):
        nonlocal live
        live = (image, theme, connected, error)

    def refresh_tray():
        if icon is not None and tray_ready.is_set():
            icon.update_menu()

    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = lambda *exc: log("".join(traceback.format_exception(*exc)))
    desktop = Desktop(root, library, feed.current, lambda: live, refresh_tray,
                      tray_ready.is_set, stop.set)

    try:
        import pystray
    except ImportError as exc:
        log(f"tray unavailable: {exc}")
    else:
        def show(_icon, _item):
            instance.show()

        def create(_icon, _item):
            open_editor.set()
            instance.show()

        def quit_app(_icon, _item):
            stop.set()

        def themes():
            def entry(theme):
                return pystray.MenuItem(
                    theme.name,
                    lambda _icon, _item: library.select(theme.id),
                    checked=lambda _item: library.snapshot()[0].id == theme.id,
                    radio=True,
                )
            return [entry(theme) for theme in library.all_themes()]

        icon = pystray.Icon("subzero", _tray_image(), "Subzero", pystray.Menu(
            pystray.MenuItem("Open Subzero", show, default=True),
            pystray.MenuItem("Create theme…", create),
            pystray.MenuItem("Themes", pystray.Menu(themes)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Subzero", quit_app),
        ))

        def ready(tray):
            try:
                tray.visible = True
                tray_ready.set()
            except Exception as exc:
                log(f"tray unavailable: {exc}")
                tray_failed.set()

        icon.run_detached(ready)

    last_desktop_error = None

    def tick():
        nonlocal last_desktop_error
        if stop.is_set():
            root.quit()
            return
        try:
            if not worker.is_alive():
                desktop.worker_stopped()
            if tray_failed.is_set():
                tray_failed.clear()
                desktop.show()
            if instance.show_requested():
                desktop.show()
                if open_editor.is_set():
                    open_editor.clear()
                    desktop.create_theme()
            desktop.tick()
        except Exception:
            error = traceback.format_exc()
            if error != last_desktop_error:
                log(error)
            last_desktop_error = error
        else:
            last_desktop_error = None
        finally:
            if stop.is_set():
                root.quit()
            else:
                root.after(80, tick)

    def display_worker():
        try:
            run_loop(stop, library, icon, feed, update_frame)
        except Exception:
            log(traceback.format_exc())

    worker = threading.Thread(target=display_worker, name="display", daemon=True)
    worker.start()
    try:
        if not background or icon is None:
            desktop.show()
        root.after(0, tick)
        root.mainloop()
    finally:
        stop.set()
        desktop.close()
        if icon is not None:
            icon.stop()
        worker.join(timeout=3)
        root.destroy()


def main() -> None:
    parser = argparse.ArgumentParser(description="Subzero cooler display")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--preview", action="store_true", help="write preview pngs and exit")
    modes.add_argument("--once", action="store_true", help="push a single frame and exit")
    modes.add_argument("--background", action="store_true", help="start in the notification area")
    args = parser.parse_args()

    if args.preview:
        with closing(SensorLink()) as link:
            reading = link.poll_ready()
        render(reading, Motion(), 1, True, "dark").save(PREVIEW_PATH, "PNG")
        render(reading, Motion(), 1, True, "light").save(LIGHT_PREVIEW_PATH, "PNG")
        log(f"preview ok={reading.ok} cpu={reading.cpu_temp} gpu={reading.gpu_temp}")
        return

    with closing(AppInstance()) as instance:
        if instance.already_running:
            if not args.background and not args.once:
                instance.show()
            return
        library = Library()
        if args.once:
            with closing(SensorLink()) as link:
                reading = link.poll_ready()
            theme, _generation = library.snapshot()
            panel = Panel()
            stage = Stage(library)
            try:
                image = stage.frame(reading, 1)
                push_frame(panel, jpeg_bytes(image), True)
                log(f"once {theme.name} ok={reading.ok} cpu={reading.cpu_temp} gpu={reading.gpu_temp}")
            finally:
                stage.close()
                panel.close()
            return

        log("starting")
        stop = threading.Event()
        try:
            serve(stop, library, instance, args.background)
        except Exception:
            log(traceback.format_exc())
            raise


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("stopped")
        sys.exit(0)
