import time
import threading

MAX_LOG_LINES = 24
RECENT_LOG_LINES = 8

class LogSystem:
    def __init__(self, max_lines=MAX_LOG_LINES):
        self.max_lines = max_lines
        self.lines = []
        self.lock = threading.Lock()

    def add(self, msg: str, level: str = "info"):
        prefix = {"error": "✗", "warn": "!", "ok": "✓"}.get(level, "·")
        entry = f"[{time.strftime('%H:%M:%S')}] {prefix} {msg}"
        with self.lock:
            self.lines.append(entry)
            if len(self.lines) > self.max_lines:
                self.lines.pop(0)
        print(entry)

    def get_recent(self, n=RECENT_LOG_LINES) -> list[str]:
        with self.lock:
            return list(self.lines[-n:])

    def clear(self):
        with self.lock:
            self.lines.clear()

log_system = LogSystem()
log_lines = log_system.lines

def add_log(msg: str, level: str = "info"):
    log_system.add(msg, level)

def log(msg: str, level: str = "info", controller=None):
    add_log(msg, level)

