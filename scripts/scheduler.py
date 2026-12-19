"""One serial queue per platform. Finish a whole pass before starting retries."""

import json
import os
import random
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

PASSES = 3
RUN_SECONDS = 480
PLATFORM_SECONDS = 150
WEB_SECONDS = 45
WEB_ATTEMPT = 20
DATASET_SECONDS = 105
DATASET_ATTEMPT = 40
SITE_GAP = 2
OPEN_AFTER = 3
COOLDOWN = 30
RETRYABLE = {"network", "server", "rate_limit"}
NETWORK = {"network", "server"}


def isolated_attempt(source, seconds):
    """Bound the entire read including DNS, redirects, parsing and browser teardown."""
    worker = Path(__file__).with_name("read_source.py")
    deadline = time.monotonic() + seconds
    with subprocess.Popen(
        [sys.executable, str(worker), source, str(deadline)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    ) as proc:
        try:
            stdout, _ = proc.communicate(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            # The new process group belongs only to this attempt (including Chromium).
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=3)
            return {"error": "network", "detail": "wall_timeout"}
        if proc.returncode:
            return {"error": "worker"}
        return json.loads(stdout)


@dataclass
class Source:
    name: str
    remaining: float = field(init=False)
    outcome: dict = field(default_factory=dict)
    trace: list = field(default_factory=list)
    ready: float = 0

    def __post_init__(self):
        self.remaining = DATASET_SECONDS if self.name == "IMDb" else WEB_SECONDS

    def stop(self, reason):
        if "values" not in self.outcome:
            self.outcome.setdefault("error", reason)
            self.outcome["stop"] = reason

    @property
    def pending(self):
        return not self.outcome or (
            self.outcome.get("error") in RETRYABLE and "stop" not in self.outcome
        )


@dataclass
class Platform:
    sources: list[Source] = field(default_factory=list)
    remaining: float = PLATFORM_SECONDS
    ready: float = 0
    consecutive: int = 0
    stopped: str = ""

    def run_pass(self, number, request, run_deadline):
        # Waiting for a different platform at a pass boundary costs this queue nothing.
        start = time.monotonic()
        deadline = min(run_deadline, start + self.remaining)
        for src in self.sources:
            if not src.pending:
                continue
            if self.stopped:
                src.stop(self.stopped)
                continue
            ready = max(src.ready, self.ready, time.monotonic())
            if ready >= deadline:
                src.stop("budget")
                continue
            wait = ready - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            before = time.monotonic()
            seconds = min(
                DATASET_ATTEMPT if src.name == "IMDb" else WEB_ATTEMPT,
                src.remaining,
                deadline - before,
            )
            if seconds < 0.1:
                src.stop("budget")
                continue
            probe = self.consecutive >= OPEN_AFTER
            try:
                result = request(src.name, seconds)
            except (OSError, ValueError, subprocess.SubprocessError):
                result = {"error": "worker"}
            end = time.monotonic()
            elapsed = end - before
            src.remaining -= elapsed
            src.outcome = result
            error = result.get("error")
            src.trace.append(
                {
                    "pass": number,
                    "seconds": round(elapsed, 3),
                    "limit": round(seconds, 3),
                    "http": result.get("http"),
                    "error": error,
                    "probe": probe,
                    "detail": result.get("detail"),
                }
            )
            self.ready = end + SITE_GAP
            if error in NETWORK:
                self.consecutive += 1
                if probe:
                    self.stopped = "circuit_open"
                elif self.consecutive >= OPEN_AFTER:
                    self.ready = end + COOLDOWN
            else:
                self.consecutive = 0
            if error in RETRYABLE:
                retry_after = result.get("retry_after", 0)
                if retry_after > 30:
                    self.stopped = "rate_limit" if error == "rate_limit" else "server"
                self.ready = max(self.ready, end + retry_after)
                src.ready = end + 2 ** (number - 1) + random.uniform(0, 0.5)
            if self.stopped:
                src.stop(self.stopped)
        self.remaining -= time.monotonic() - start
        if self.stopped:
            for src in self.sources:
                if src.pending:
                    src.stop(self.stopped)


def schedule(names, request):
    platforms = {}
    for name in sorted(set(names)):
        site = name.split("/")[0]
        platforms.setdefault(site, Platform()).sources.append(Source(name))
    if not platforms:
        return {}
    deadline = time.monotonic() + RUN_SECONDS
    with ThreadPoolExecutor(max_workers=4) as pool:
        for number in range(1, PASSES + 1):
            jobs = [
                pool.submit(p.run_pass, number, request, deadline)
                for p in platforms.values()
                if any(s.pending for s in p.sources)
            ]
            if not jobs:
                break
            for job in jobs:
                job.result()
    return {
        src.name: {**src.outcome, "attempts": len(src.trace), "trace": src.trace}
        for p in platforms.values()
        for src in p.sources
    }
