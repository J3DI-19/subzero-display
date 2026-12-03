"""Still images, GIFs, and video for a custom theme.

Video is decoded in software. The cooler app exists because the stock
software was decoding on the GPU. ffmpeg is started with hardware
acceleration off, and frames are only pulled as fast as the display draws.
"""

import math
import os
import subprocess
from pathlib import Path
from shutil import which

from PIL import Image, ImageSequence

from library import IMAGE_SUFFIXES, VIDEO_SUFFIXES

SIZE = 480
FRAME_BYTES = SIZE * SIZE * 3
DISPLAY_FPS = 2
FRAME_S = 1 / DISPLAY_FPS
VIDEO_FPS = 5
VIDEO_FRAME_S = 1 / VIDEO_FPS
MAX_GIF_FRAMES = 90
def ffmpeg_path() -> Path | None:
    found = which(os.environ.get("SUBZERO_FFMPEG", "").strip() or "ffmpeg")
    return Path(found) if found else None


def classify(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in VIDEO_SUFFIXES:
        return "video"
    if suffix not in IMAGE_SUFFIXES and suffix != ".gif":
        return "video" if suffix in {".ts", ".wmv"} else "image"
    if suffix in {".gif", ".webp"}:
        try:
            with Image.open(path) as image:
                if getattr(image, "n_frames", 1) > 1:
                    return "gif"
        except OSError:
            return "image"
    return "image"


def cover(image: Image.Image, size: int = SIZE) -> Image.Image:
    image = image.convert("RGB")
    width, height = image.size
    if width < 1 or height < 1:
        return Image.new("RGB", (size, size), (0, 0, 0))
    scale = max(size / width, size / height)
    resized = image.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.Resampling.LANCZOS)
    left = (resized.width - size) // 2
    top = (resized.height - size) // 2
    return resized.crop((left, top, left + size, top + size))


class Reel:
    """Current picture for one theme. Call close() before dropping it."""

    def __init__(self, kind: str, path: str, *, video_fps: int = VIDEO_FPS) -> None:
        self.kind = kind
        self.path = path
        self._video_fps = video_fps
        self._video_interval = 1 / video_fps
        self.error = ""
        self._frames: list[Image.Image] = []
        self._holds: list[float] = []
        self._index = 0
        self._held = 0.0
        self._proc: subprocess.Popen | None = None
        self._video_frame: Image.Image | None = None
        self._open()

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            proc.kill()
            proc.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            if proc.stdout is not None:
                proc.stdout.close()

    def frame(self, dt: float) -> Image.Image | None:
        if self.error:
            return None
        if self.kind == "video":
            if self._video_frame is None:
                self._video_frame = self._read_video()
                return self._video_frame
            self._held += max(0.0, dt)
            while self._held + 1e-9 >= self._video_interval:
                self._held = max(0.0, self._held - self._video_interval)
                self._video_frame = self._read_video()
                if self._video_frame is None:
                    break
            return self._video_frame
        if not self._frames:
            return None
        if self.kind == "image" or len(self._frames) == 1:
            return self._frames[0]
        self._held += max(0.0, dt) % sum(self._holds)
        while self._held >= self._holds[self._index]:
            self._held -= self._holds[self._index]
            self._index = (self._index + 1) % len(self._frames)
        return self._frames[self._index]

    def _open(self) -> None:
        file_path = Path(self.path)
        if not file_path.exists():
            self.error = "file missing"
            return
        try:
            if self.kind == "video":
                self._open_video(file_path)
            elif self.kind == "gif":
                self._open_gif(file_path)
            else:
                with Image.open(file_path) as image:
                    self._frames = [cover(image)]
                    self._holds = [1.0]
        except Exception as exc:
            self.error = str(exc)

    def _open_gif(self, file_path: Path) -> None:
        with Image.open(file_path) as image:
            count = int(getattr(image, "n_frames", 1))
            step = max(1, math.ceil(count / MAX_GIF_FRAMES))
            for index, frame in enumerate(ImageSequence.Iterator(image)):
                duration = float(frame.info.get("duration", image.info.get("duration", 100)) or 100) / 1000.0
                if index % step == 0:
                    self._frames.append(cover(frame))
                    self._holds.append(0.0)
                self._holds[-1] += duration
        if not self._frames:
            self.error = "empty gif"

    def _open_video(self, file_path: Path) -> None:
        program = ffmpeg_path()
        if program is None:
            self.error = "ffmpeg not found"
            return
        command = [
            str(program),
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-hwaccel",
            "none",
            "-stream_loop",
            "-1",
            "-i",
            str(file_path),
            "-an",
            "-vf",
            f"fps={self._video_fps}:start_time=0:round=up,"
            "scale=480:480:force_original_aspect_ratio=increase,crop=480:480,setsar=1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ]
        self._proc = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=FRAME_BYTES,
            creationflags=0x08000000,
        )

    def _read_video(self) -> Image.Image | None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            self.error = self.error or "video stopped"
            return None
        blob = proc.stdout.read(FRAME_BYTES)
        if len(blob) != FRAME_BYTES:
            self.error = "video stopped"
            self.close()
            return None
        return Image.frombytes("RGB", (SIZE, SIZE), blob)
