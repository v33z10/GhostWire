"""Non-blocking sound playback built on ``pygame.mixer``.

Supported natively: ``.wav``, ``.mp3``, ``.ogg``, ``.flac``.
``.m4a`` (and anything else SDL_mixer cannot decode) is transcoded through
``ffmpeg`` when it is available on ``PATH``; otherwise the request degrades to
the Windows system notification sound instead of failing silently.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

LOG = logging.getLogger(__name__)

__all__ = ["AudioService"]

_NATIVE_SUFFIXES = {".wav", ".mp3", ".ogg", ".flac"}
_PREVIEW_LIMIT = 8


class AudioService:
    """Thread-safe, fire-and-forget audio playback."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._mixer_ready = False
        self._mixer_failed = False
        self._cache: dict[str, Any] = {}
        self.last_error: str | None = None

    # ------------------------------------------------------------------ API
    def play(self, path: str | Path) -> None:
        """Start playback on a worker thread. Never blocks the UI."""
        source = Path(path)
        if not source.is_file():
            self.last_error = f"missing sound file: {source}"
            LOG.warning(self.last_error)
            return
        thread = threading.Thread(target=self._play_blocking, args=(source,), daemon=True)
        thread.start()

    def play_default(self, kind: str = "activation") -> None:
        """Play one of the bundled Windows defaults."""
        from config.paths import default_activation_sound, default_deactivation_sound

        fallback = default_activation_sound() if kind == "activation" else default_deactivation_sound()
        if fallback:
            self.play(fallback)

    def stop_all(self) -> None:
        if not self._mixer_ready:
            return
        try:
            import pygame

            pygame.mixer.stop()
        except Exception:  # pragma: no cover - mixer shutdown is best effort
            pass

    # ------------------------------------------------------------- internals
    def _play_blocking(self, source: Path) -> None:
        try:
            sound = self._load_sound(source)
        except Exception as exc:  # noqa: BLE001 - backend errors are reported, not raised
            self.last_error = str(exc)
            LOG.warning("cannot load %s: %s", source, exc)
            self._fallback_play(source)
            return
        try:
            channel = sound.play()
            if channel is not None:
                channel.set_volume(0.85)
        except Exception as exc:  # pragma: no cover - device removal mid-play
            self.last_error = str(exc)
            LOG.warning("cannot play %s: %s", source, exc)

    def _load_sound(self, source: Path) -> Any:
        import pygame

        self._ensure_mixer()
        key = self._cache_key(source)
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None:
            return cached

        playable = source
        if source.suffix.lower() not in _NATIVE_SUFFIXES:
            converted = self._transcode(source)
            if converted is not None:
                playable = converted

        sound = pygame.mixer.Sound(str(playable))
        with self._lock:
            if len(self._cache) >= _PREVIEW_LIMIT:
                self._cache.clear()
            self._cache[key] = sound
        return sound

    def _ensure_mixer(self) -> None:
        if self._mixer_ready:
            return
        if self._mixer_failed:
            raise RuntimeError("audio device unavailable")
        import pygame

        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=512)
            self._mixer_ready = True
        except Exception as exc:  # noqa: BLE001 - no device / exclusive mode
            self._mixer_failed = True
            raise RuntimeError(f"audio device unavailable: {exc}") from exc

    @staticmethod
    def _cache_key(source: Path) -> str:
        try:
            stat = source.stat()
            stamp = f"{stat.st_mtime_ns}:{stat.st_size}"
        except OSError:
            stamp = "0"
        return f"{source}|{stamp}"

    def _transcode(self, source: Path) -> Path | None:
        """Convert an unsupported container to OGG via ffmpeg (cached)."""
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return None
        digest = hashlib.sha1(self._cache_key(source).encode("utf-8")).hexdigest()[:16]
        cache_dir = Path(tempfile.gettempdir()) / "GhostWire" / "audio"
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None
        target = cache_dir / f"{digest}.ogg"
        if target.is_file():
            return target
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(source),
                    "-vn",
                    "-c:a",
                    "libvorbis",
                    str(target),
                ],
                check=True,
                capture_output=True,
                timeout=45,
                creationflags=creationflags,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return target if target.is_file() else None

    def _fallback_play(self, source: Path) -> None:
        """Last resort so a broken selection is still audible."""
        if os.name != "nt":
            return
        if source.suffix.lower() == ".wav":
            try:
                import winsound

                winsound.PlaySound(str(source), winsound.SND_FILENAME | winsound.SND_ASYNC)
                return
            except Exception:  # pragma: no cover - platform specific
                LOG.debug("winsound fallback failed for %s", source)
                return
        from config.paths import default_activation_sound

        fallback = default_activation_sound()
        if fallback and Path(fallback) != source:
            LOG.info("playing the Windows default instead of %s", source)
            self.play(fallback)
