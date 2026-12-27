"""Animations of the results: pictures written one after the other into a video (MP4) or an animated picture (GIF).

A GIF needs nothing but Pillow, which the window already brings; a video needs the ffmpeg encoder of the optional
``imageio-ffmpeg`` package (``pip install easyfoam[movie]``).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import numpy as np

#: file ending -> what it is called in a file dialog
FORMATS = {".mp4": "Video (*.mp4)", ".gif": "Animated picture (*.gif)"}
MP4_HINT = "saving a video needs the imageio-ffmpeg package (pip install easyfoam[movie]); a GIF needs nothing more"
MOST_FPS = 60.0


def mp4_ready() -> bool:
    """Whether a video can be written on this computer."""
    try:
        import imageio_ffmpeg

        imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError, OSError):
        return False
    return True


def chosen_times(times: Sequence[float], first: float | None = None, last: float | None = None,
                 every: int = 1) -> list[float]:  # fmt: skip
    """The saved times an animation shows: from ``first`` to ``last``, every ``every``-th one, the last one included."""
    span = [t for t in times if (first is None or t >= first - 1e-12) and (last is None or t <= last + 1e-12)]
    picked = span[:: max(1, int(every))]
    if span and picked[-1] != span[-1]:
        picked.append(span[-1])
    return picked


def seconds(frames: int, fps: float) -> float:
    """How long an animation of so many pictures plays."""
    return frames / fps if fps > 0 else 0.0


def _picture(frame, size: tuple[int, int] | None = None) -> np.ndarray:
    """A frame as rows of red, green and blue bytes, of even width and height (video encoders want that), and of
    the size of the first frame if the window was resized meanwhile."""
    image = np.asarray(frame)
    if image.ndim != 3 or image.shape[2] < 3:
        raise ValueError("a frame must be a picture in colour: height x width x 3")
    if image.dtype != np.uint8:
        image = np.clip(image * (255.0 if image.max(initial=0) <= 1.0 else 1.0), 0, 255).astype(np.uint8)
    image = image[:, :, :3]
    height, width = size or (image.shape[0] - image.shape[0] % 2, image.shape[1] - image.shape[1] % 2)
    if height < 2 or width < 2:
        raise ValueError("the picture is too small to animate")
    fitted = np.zeros((height, width, 3), np.uint8)
    h, w = min(height, image.shape[0]), min(width, image.shape[1])
    fitted[:h, :w] = image[:h, :w]
    return np.ascontiguousarray(fitted)


class Movie:
    """Writes frames into ``path``; the ending of the name says what is written (.mp4 or .gif).

    Use it in a ``with`` block: a file that could not be finished is removed again.
    """

    def __init__(self, path: Path, fps: float = 10.0) -> None:
        self.path = Path(path)
        self.kind = self.path.suffix.lower()
        if self.kind not in FORMATS:
            raise ValueError(f"an animation is saved as {' or '.join(FORMATS)}, not as “{self.path.suffix}”")
        if not 0 < fps <= MOST_FPS:
            raise ValueError(f"frames per second must lie between 0 and {MOST_FPS:g}")
        if self.kind == ".mp4" and not mp4_ready():
            raise ValueError(MP4_HINT)
        self.fps = float(fps)
        self.frames = 0
        self._size: tuple[int, int] | None = None
        self._writer = None  # the video encoder, once the first frame says how large the pictures are
        self._images: list = []  # the pictures of a GIF, each with its own 256 colours

    def add(self, frame) -> None:
        image = _picture(frame, self._size)
        self._size = image.shape[:2]
        if self.kind == ".mp4":
            if self._writer is None:
                import imageio_ffmpeg

                self._writer = imageio_ffmpeg.write_frames(
                    str(self.path), (image.shape[1], image.shape[0]), fps=self.fps, quality=8, macro_block_size=2,
                    ffmpeg_log_level="error",
                )  # fmt: skip
                self._writer.send(None)
            self._writer.send(image)
        else:
            from PIL import Image

            # flat colours and sharp edges: no dithering keeps them clean and the file small
            self._images.append(Image.fromarray(image).quantize(colors=256, dither=Image.Dither.NONE))
        self.frames += 1

    def close(self) -> Path:
        if self._writer is not None:
            self._writer.close()
            self._writer = None
        elif self.kind == ".gif" and self._images:
            first, rest = self._images[0], self._images[1:]
            first.save(self.path, save_all=True, append_images=rest, duration=max(20, round(1000.0 / self.fps)), loop=0)
            self._images = []
        if not self.frames:
            raise ValueError("there was nothing to animate")
        return self.path

    def abandon(self) -> None:
        """Stop, and leave no half-written file behind."""
        if self._writer is not None:
            try:
                self._writer.close()
            except (OSError, RuntimeError):
                pass
            self._writer = None
        self._images = []
        self.path.unlink(missing_ok=True)

    def __enter__(self) -> Movie:
        return self

    def __exit__(self, kind, _value, _trace) -> None:
        if kind is None:
            self.close()
        else:
            self.abandon()
