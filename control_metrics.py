"""Read-only, operator-authorized numeric resource overview.

Linux values describe what this service sees in /proc (often the host's
aggregate CPU/memory/uptime even inside containers), not container quota or
individual processes. Disk capacity refers to the filesystem containing the
configured data directory. No paths, hardware IDs, hostnames, commands,
process names, credentials or other identifying fields leave the endpoint.
"""
from __future__ import annotations

import math
from pathlib import Path
import shutil
import sys
import time
from threading import Lock
from copy import deepcopy
from typing import Callable

CACHE_SECONDS = 2.0
CPU_SAMPLE_SECONDS = 0.1
MAX_PROC_BYTES = 65536
MAX_COUNTER = (1 << 64) - 1
# Convert /proc kB to bytes without overflowing JSON-safe integer range.
MAX_SAFE_JSON = (1 << 53) - 1


def parse_cpu_stat(line: str) -> tuple[int, ...] | None:
    """Aggregate CPU counters only: user,nice,system,idle,iowait,irq,softirq,steal.
    guest/guest_nice are already included in user/nice and must not be added.
    """
    parts = line.split()
    if not parts or parts[0] != "cpu" or not 5 <= len(parts) <= 11:
        return None
    counters = parts[1:9]
    if any(not value.isascii() or not value.isdigit() or len(value) > 20 for value in counters):
        return None
    values = tuple(int(value) for value in counters)
    if any(value > MAX_COUNTER for value in values):
        return None
    return values + (0,) * (8 - len(values))


def cpu_percent(first: tuple[int, ...] | None, second: tuple[int, ...] | None) -> float | None:
    if first is None or second is None or len(first) != 8 or len(second) != 8:
        return None
    diffs = tuple(after-before for before, after in zip(first, second))
    if any(diff < 0 for diff in diffs):
        # A reset, changed accounting, or iowait counter moving backwards
        # makes this bounded sample unreliable.
        return None
    total = sum(diffs)
    if total <= 0:
        return None
    idle = diffs[3] + diffs[4]
    return round(100.0 * (total-idle) / total, 1)


def parse_meminfo(text: str) -> dict:
    entries: dict[str, int | None] = {"MemTotal": None, "MemAvailable": None}
    found: set[str] = set()
    for line in text.splitlines():
        key, sep, raw = line.partition(":")
        if not sep or key not in entries:
            continue
        if key in found:
            entries[key] = None
            continue
        found.add(key)
        parts = raw.split()
        if len(parts) != 2 or parts[1] != "kB" or not parts[0].isascii() or not parts[0].isdigit() or len(parts[0]) > 16:
            continue
        value = int(parts[0]) * 1024
        if value <= MAX_SAFE_JSON:
            entries[key] = value
    total = entries["MemTotal"]
    available = entries["MemAvailable"]
    if total is None or total <= 0:
        total = None
    if total is None or available is None or available > total:
        available = None
    # Missing MemAvailable is not equivalent to MemFree.
    return {"total_bytes": total, "available_bytes": available}


def parse_uptime(text: str) -> int | None:
    parts = text.split()
    if not parts or len(parts[0]) > 32:
        return None
    try:
        seconds = float(parts[0])
    except ValueError:
        return None
    return int(seconds) if math.isfinite(seconds) and 0 <= seconds <= MAX_SAFE_JSON else None


def _read_first_line(path: Path) -> str | None:
    try:
        with path.open("rb") as stream:
            raw = stream.readline(4096)
        if not raw or len(raw) >= 4096 or not raw.endswith(b"\n"):
            return None
        return raw.decode("ascii")
    except (OSError, UnicodeError):
        return None


def _read_bounded(path: Path, limit=MAX_PROC_BYTES) -> str | None:
    try:
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            return None
        return raw.decode("ascii")
    except (OSError, UnicodeError):
        return None


def collect_metrics(directory: Path | str, *, proc_root: Path = Path("/proc"),
                    linux: bool | None = None, sleeper: Callable[[float], None] = time.sleep,
                    wallclock: Callable[[], float] = time.time,
                    disk_usage: Callable = shutil.disk_usage) -> dict:
    """Collect at most two short CPU reads, one bounded memory read, one
    uptime read, and one filesystem capacity read. No background work.
    """
    is_linux = sys.platform.startswith("linux") if linux is None else linux
    cpu = uptime = None
    memory = {"total_bytes": None, "available_bytes": None}
    if is_linux:
        first_line = _read_first_line(proc_root / "stat")
        first = parse_cpu_stat(first_line) if first_line is not None else None
        if first is not None:
            sleeper(CPU_SAMPLE_SECONDS)
            second_line = _read_first_line(proc_root / "stat")
            second = parse_cpu_stat(second_line) if second_line is not None else None
            cpu = cpu_percent(first, second)
        memory_text = _read_bounded(proc_root / "meminfo")
        if memory_text is not None:
            memory = parse_meminfo(memory_text)
        uptime_text = _read_bounded(proc_root / "uptime", limit=256)
        if uptime_text is not None:
            uptime = parse_uptime(uptime_text)
    disk = {"total_bytes": None, "free_bytes": None}
    try:
        usage = disk_usage(directory)
        total, free = usage.total, usage.free
        if type(total) is int and type(free) is int and 0 < total <= MAX_SAFE_JSON and 0 <= free <= total:
            disk = {"total_bytes": total, "free_bytes": free}
    except (OSError, ValueError, OverflowError):
        pass
    return {
        "scope": "linux-proc" if is_linux else "unavailable",
        "sampled_at": int(wallclock()),
        "cpu_percent": cpu, "memory": memory, "uptime_seconds": uptime,
        "disk": disk,
    }


class MetricsCache:
    """One bounded shared snapshot per process; concurrent refreshes coalesce."""

    def __init__(self, directory: Path | str, *, collect=None, clock=time.monotonic):
        self._directory = directory
        self._collect = collect or collect_metrics
        self._clock = clock
        self._lock = Lock()
        self._snapshot: dict | None = None
        self._expires = 0.0

    def get(self) -> dict:
        with self._lock:
            if self._snapshot is None or self._clock() >= self._expires:
                # The lock also serializes the small sampling window. No user-
                # keyed cache or growing state, and authorization occurs first.
                self._snapshot = self._collect(self._directory)
                self._expires = self._clock() + CACHE_SECONDS
            return deepcopy(self._snapshot)


def register_metrics(app, require_operator, directory, *, collector=None, clock=time.monotonic):
    """Register authenticated read-only route. Constructing it performs no I/O."""
    cache = MetricsCache(directory, collect=collector, clock=clock)

    @app.get("/api/control/metrics")
    def control_metrics():
        # This guard must abort unauthorized/ordinary-account requests.
        # Do not even consult the cache until permission has been verified.
        require_operator()
        return cache.get(), 200, {"Cache-Control": "no-store"}

    return cache
