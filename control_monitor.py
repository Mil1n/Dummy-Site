"""Explicit, local-only MilinCloud self-monitor. No service is installed or started."""

from __future__ import annotations

import argparse
from contextlib import contextmanager, closing
from dataclasses import dataclass
import http.client
import json
import math
import os
from pathlib import Path
import socket
import sqlite3
import threading
import time

HOST = "127.0.0.1"
PORT = 8080
STATUS_PATH = "/api/lab/status"
EXPECTED = {"status": "ok", "service": "MilinCloud demo"}
PERIODS = {"1h": 3600, "24h": 86400, "7d": 7 * 86400}
INTERVAL_SECONDS = 30
STALE_SECONDS = 90
TIMEOUT_SECONDS = 3.0
MAX_RESPONSE_BYTES = 1024
MAX_SAMPLES = 20_160
MAX_BUCKETS = 300
STATUSES = frozenset({"ok", "timeout", "network_error", "http_error", "invalid_response", "too_large"})
DB_NAME = "self-monitor.sqlite3"
LOCK_NAME = "self-monitor.lock"


@dataclass(frozen=True)
class Sample:
    timestamp: int
    status: str
    latency_ms: int


def data_directory(directory=None):
    root = Path(__file__).resolve().parent
    path = Path(directory if directory is not None else os.getenv("MILIN_DATA", str(Path.home() / ".milincloud"))).resolve()
    if path == root or path.is_relative_to(root):
        raise ValueError("Keep MILIN_DATA outside the web root")
    return path


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def validate_response(status, content_type, payload):
    """Return only a fixed status code, never store the response or exception text."""
    if status != 200:
        return "http_error"
    if len(payload) > MAX_RESPONSE_BYTES:
        return "too_large"
    if str(content_type).split(";", 1)[0].strip().lower() != "application/json":
        return "invalid_response"
    try:
        body = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (UnicodeError, ValueError, RecursionError):
        return "invalid_response"
    return "ok" if type(body) is dict and body == EXPECTED else "invalid_response"


def probe_status():
    """One fixed loopback request. HTTPConnection does not use proxy env vars or redirects."""
    start = time.monotonic()
    connection = http.client.HTTPConnection(HOST, PORT, timeout=TIMEOUT_SECONDS)
    timed_out = threading.Event()
    watchdog = None
    response = None
    code = "network_error"
    try:
        connection.connect()
        sock = connection.sock
        remaining = TIMEOUT_SECONDS - (time.monotonic() - start)
        if remaining <= 0 or sock is None:
            raise TimeoutError()
        sock.settimeout(remaining)

        # Interrupt even a response that trickles bytes below the socket's per-read timeout.
        def interrupt():
            timed_out.set()
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        watchdog = threading.Timer(remaining, interrupt)
        watchdog.daemon = True
        watchdog.start()
        connection.request("GET", STATUS_PATH, headers={"Accept": "application/json", "Connection": "close"})
        response = connection.getresponse()
        if response.status != 200:
            code = "http_error"  # Never follow Location or read its response body.
        else:
            length = response.getheader("Content-Length")
            if length is not None and (not length.isdecimal() or len(length) > 10):
                code = "invalid_response"
            elif length is not None and int(length) > MAX_RESPONSE_BYTES:
                code = "too_large"
            else:
                body = response.read(MAX_RESPONSE_BYTES + 1)
                code = validate_response(response.status, response.getheader("Content-Type"), body)
    except (TimeoutError, socket.timeout):
        code = "timeout"
    except http.client.HTTPException:
        code = "invalid_response"
    except OSError:
        code = "network_error"
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if response is not None:
            response.close()
        connection.close()
    if timed_out.is_set() or time.monotonic() - start > TIMEOUT_SECONDS:
        code = "timeout"
    return Sample(int(time.time()), code, max(0, round((time.monotonic() - start) * 1000)))


@contextmanager
def exclusive_writer(directory):
    """A lock handle is held for the whole CLI run; OS releases it on process exit."""
    path = data_directory(directory)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (path / LOCK_NAME).open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if not handle.tell():
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise RuntimeError("Another self-monitor is already running") from error
            try:
                yield path
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise RuntimeError("Another self-monitor is already running") from error
            try:
                yield path
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _database(directory):
    return data_directory(directory) / DB_NAME


def write_sample(directory, sample):
    """Append a sanitized sample and enforce both age and count retention."""
    if (type(sample.timestamp) is not int or sample.timestamp < 0 or sample.status not in STATUSES
            or type(sample.latency_ms) is not int or not 0 <= sample.latency_ms <= 60_000):
        raise ValueError("Invalid monitor sample")
    db = _database(directory)
    db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(db, timeout=4)) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS samples (id INTEGER PRIMARY KEY, timestamp INTEGER NOT NULL, status TEXT NOT NULL, latency_ms INTEGER NOT NULL)")
        conn.execute("CREATE INDEX IF NOT EXISTS samples_timestamp ON samples(timestamp, id)")
        conn.execute("INSERT INTO samples(timestamp,status,latency_ms) VALUES(?,?,?)", (sample.timestamp, sample.status, sample.latency_ms))
        conn.execute("DELETE FROM samples WHERE timestamp < ?", (sample.timestamp - PERIODS["7d"],))
        conn.execute("DELETE FROM samples WHERE id IN (SELECT id FROM samples ORDER BY timestamp DESC,id DESC LIMIT -1 OFFSET ?)", (MAX_SAMPLES,))


def summarize_samples(samples, period="24h", now=None, last=None):
    """Aggregate actual samples; empty buckets are missing observations, not outages."""
    if period not in PERIODS:
        raise ValueError("Invalid monitor period")
    now = int(time.time()) if now is None else int(now)
    start = now - PERIODS[period]
    stride = max(INTERVAL_SECONDS, math.ceil((PERIODS[period] + 1) / MAX_BUCKETS))
    count_buckets = math.ceil((PERIODS[period] + 1) / stride)
    buckets = [{"from": start + i * stride, "to": min(now, start + (i + 1) * stride - 1), "count": 0, "success": 0, "failures": 0, "latencySum": 0} for i in range(count_buckets)]
    failures = {status: 0 for status in sorted(STATUSES - {"ok"})}
    count = success = 0
    successful_ms = []
    observed = last
    for s in samples:
        if (type(s.timestamp) is not int or s.timestamp > now or s.timestamp < 0 or s.status not in STATUSES
                or type(s.latency_ms) is not int or not 0 <= s.latency_ms <= 60_000):
            continue
        if observed is None or s.timestamp >= observed.timestamp:
            observed = s
        if s.timestamp < start:
            continue
        bucket = buckets[min(count_buckets - 1, (s.timestamp - start) // stride)]
        count += 1
        bucket["count"] += 1
        if s.status == "ok":
            success += 1
            successful_ms.append(s.latency_ms)
            bucket["success"] += 1
            bucket["latencySum"] += s.latency_ms
        else:
            failures[s.status] += 1
            bucket["failures"] += 1
    for bucket in buckets:
        total = bucket.pop("latencySum")
        bucket["latencyMeanMs"] = round(total / bucket["success"], 1) if bucket["success"] else None
    if observed and (observed.timestamp > now or observed.timestamp < 0 or observed.status not in STATUSES or type(observed.latency_ms) is not int or not 0 <= observed.latency_ms <= 60_000):
        observed = None
    age = now - observed.timestamp if observed else None
    return {
        "period": period, "from": start, "to": now,
        "intervalSeconds": INTERVAL_SECONDS, "staleAfterSeconds": STALE_SECONDS,
        "sampleCount": count, "successCount": success, "failureCount": count - success,
        "successRate": round(100 * success / count, 2) if count else None,
        "latencyMeanMs": round(sum(successful_ms) / success, 1) if success else None,
        "latencyMaxMs": max(successful_ms) if success else None,
        "failureReasons": failures, "buckets": buckets,
        "freshness": "never" if age is None else "stale" if age > STALE_SECONDS else "recent",
        "lastSample": {"timestamp": observed.timestamp, "status": observed.status, "latencyMs": observed.latency_ms, "ageSeconds": age} if observed else None,
    }


def read_monitor(directory, period="24h", now=None):
    if period not in PERIODS:
        raise ValueError("Invalid monitor period")
    now = int(time.time()) if now is None else int(now)
    db = _database(directory)
    if not db.is_file():
        return summarize_samples([], period, now)
    # The API reader never creates a database or installs/starts the monitor.
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=4)) as conn:
        conn.execute("BEGIN")
        rows = conn.execute("SELECT timestamp,status,latency_ms FROM samples WHERE timestamp BETWEEN ? AND ? ORDER BY timestamp,id LIMIT ?", (now - PERIODS[period], now, MAX_SAMPLES)).fetchall()
        latest = conn.execute("SELECT timestamp,status,latency_ms FROM samples WHERE timestamp <= ? ORDER BY timestamp DESC,id DESC LIMIT 1", (now,)).fetchone()
    return summarize_samples([Sample(*row) for row in rows], period, now, Sample(*latest) if latest else None)


def register_monitor(app, require_operator, directory):
    """Register a read-only operator endpoint. No monitor process is started."""
    from flask import request, abort

    @app.get("/api/control/monitor")
    def monitor_view():
        require_operator()
        if set(request.args) - {"period"} or len(request.args.getlist("period")) > 1:
            abort(400)
        period = request.args.get("period", "24h")
        if period not in PERIODS:
            abort(400)
        try:
            return read_monitor(directory, period)
        except (sqlite3.Error, OSError, ValueError):
            return {"error": "Monitor data unavailable"}, 503


def main(argv=None):
    parser = argparse.ArgumentParser(description="Explicit MilinCloud fixed-loopback self-monitor (no automatic startup)")
    parser.add_argument("--once", action="store_true", help="Take exactly one sample then exit")
    args = parser.parse_args(argv)
    try:
        with exclusive_writer(data_directory()) as directory:
            while True:
                started = time.monotonic()
                sample = probe_status()
                write_sample(directory, sample)
                print(f"{sample.timestamp} {sample.status} {sample.latency_ms}ms", flush=True)
                if args.once:
                    return 0
                time.sleep(max(0, INTERVAL_SECONDS - (time.monotonic() - started)))
    except KeyboardInterrupt:
        return 0
    except (OSError, sqlite3.Error, RuntimeError, ValueError):
        print("Self-monitor stopped: storage unavailable or another writer is active.", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
