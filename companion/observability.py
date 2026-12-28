"""Logs and metrics that never contain what people write.

* JSON log lines (one event per line) that log tools and cloud services can search.
* A request id on every line, so one request can be followed through the logs.
* Counters and timings, readable in Prometheus text format (see /metrics in web.py).
Privacy rule: events carry counts, labels and timings only. Never message text, never a username.
"""
import contextvars
import json
import logging
import threading
import time
from collections import Counter, defaultdict

request_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {"ts": round(record.created, 3), "level": record.levelname, "logger": record.name,
                "request_id": request_id.get(), "msg": record.getMessage()}
        line.update(getattr(record, "fields", {}))
        if record.exc_info:
            line["error"] = record.exc_info[0].__name__          # the type only: messages can echo user text
        return json.dumps(line, default=str)


def configure_logging(level: str = "INFO", as_json: bool = True) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter() if as_json else logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    handler._companion = True                       # so we only ever replace our own handler on a second call
    root = logging.getLogger()
    root.handlers[:] = [h for h in root.handlers if not getattr(h, "_companion", False)] + [handler]
    root.setLevel(level)


def log_event(logger: logging.Logger, event: str, **fields) -> None:
    logger.info(event, extra={"fields": fields})


class Metrics:
    """A tiny thread-safe metrics store: counters plus sum/count timings."""

    def __init__(self):
        self._lock = threading.Lock()
        self._counters: Counter = Counter()
        self._timings: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])

    def inc(self, name: str, amount: int = 1, **labels: str) -> None:
        with self._lock:
            self._counters[(name, tuple(sorted(labels.items())))] += amount

    def observe(self, name: str, seconds: float) -> None:
        with self._lock:
            entry = self._timings[name]
            entry[0] += seconds
            entry[1] += 1

    def timer(self, name: str):
        metrics = self

        class _Timer:
            def __enter__(self):
                self.start = time.perf_counter()
                return self

            def __exit__(self, *exc):
                metrics.observe(name, time.perf_counter() - self.start)

        return _Timer()

    def value(self, name: str, **labels: str) -> int:
        with self._lock:
            return self._counters[(name, tuple(sorted(labels.items())))]

    def render(self) -> str:
        """Prometheus text exposition format."""
        with self._lock:
            lines = []
            for (name, labels), value in sorted(self._counters.items()):
                tag = "{" + ",".join(f'{k}="{v}"' for k, v in labels) + "}" if labels else ""
                lines.append(f"companion_{name}_total{tag} {value}")
            for name, (total, count) in sorted(self._timings.items()):
                lines += [f"companion_{name}_seconds_sum {total:.4f}", f"companion_{name}_seconds_count {count}"]
        return "\n".join(lines) + "\n"
