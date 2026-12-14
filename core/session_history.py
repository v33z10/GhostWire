"""Local session summaries and time series without packet content."""

from __future__ import annotations

import csv
import json
import logging
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from config.paths import state_dir

LOG = logging.getLogger(__name__)
_MAX_RECORDS = 20
_MAX_SAMPLES = 600


@dataclass
class SessionRecord:
    started: str
    backend: str
    mode: str
    duration: float = 0.0
    reason: str = ""
    stop_ms: float | None = None
    samples: list[tuple[float, int, int, int]] = field(default_factory=list)


class SessionHistory:
    def __init__(self) -> None:
        self.path = state_dir() / "sessions.json"
        self.records: list[SessionRecord] = []
        self.current: SessionRecord | None = None
        self._start = 0.0
        self._period = 1.0
        try:
            if self.path.is_file() and self.path.stat().st_size <= 1024 * 1024:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    for item in data[-_MAX_RECORDS:]:
                        record = SessionRecord(**item)
                        if all(isinstance(value, str) for value in (record.started, record.backend, record.mode, record.reason)) and (
                            isinstance(record.duration, (int, float))
                            and (record.stop_ms is None or isinstance(record.stop_ms, (int, float)))
                            and isinstance(record.samples, list)
                            and all(isinstance(sample, list) and len(sample) == 4
                                    and all(isinstance(value, (int, float)) and 0 <= value < float("inf") for value in sample)
                                    for sample in record.samples)
                        ):
                            self.records.append(record)
        except (OSError, ValueError, TypeError, RecursionError):
            LOG.warning("Could not read the local session history", exc_info=True)
            self.records.clear()

    def begin(self, backend) -> None:
        self.current = SessionRecord(datetime.now().astimezone().isoformat(timespec="seconds"), backend.name, "")
        self._start = time.monotonic()
        self._period = 1.0
        self.sample(backend, force=True)

    def sample(self, backend, *, force: bool = False) -> None:
        if self.current is None:
            return
        seconds = round(time.monotonic() - self._start, 3)
        samples = self.current.samples
        if not force and samples and seconds - samples[-1][0] < self._period:
            return
        if len(samples) >= _MAX_SAMPLES:
            samples[:] = samples[::2]
            self._period *= 2
        samples.append((seconds, getattr(backend, "packets_seen", 0), getattr(backend, "packets_held", 0),
                        getattr(backend, "send_errors", 0)))

    def finish(self, backend, mode: str, reason: str) -> None:
        record = self.current
        if record is None:
            return
        self.sample(backend, force=True)
        record.mode = mode
        record.duration = record.samples[-1][0]
        record.stop_ms = getattr(backend, "last_stop_ms", None)
        record.reason = reason
        self.current = None
        self.records.append(record)
        self.records[:] = self.records[-_MAX_RECORDS:]
        self._save()

    def _save(self) -> None:
        temp = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False, encoding="utf-8",
                                             mode="w", prefix=".sessions-") as stream:
                temp = Path(stream.name)
                json.dump([asdict(record) for record in self.records], stream, separators=(",", ":"))
            os.replace(temp, self.path)
        except OSError:
            LOG.warning("Could not save the local session history", exc_info=True)
        finally:
            if temp is not None:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    LOG.debug("Could not clean up temporary history file", exc_info=True)


def export_session(record: SessionRecord, path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(("started", "backend", "mode", "duration_s", "reason", "stop_ms",
                         "elapsed_s", "seen", "held", "send_errors"))
        for sample in record.samples:
            writer.writerow((record.started, record.backend, record.mode, record.duration, record.reason,
                             record.stop_ms, *sample))
