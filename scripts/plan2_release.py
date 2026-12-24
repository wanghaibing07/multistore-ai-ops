"""Staged application replacement for plan2-cloud.ps1. Runs on the host via stdin."""
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from typing import Callable

ITEMS = ("backend", "tests", "API_CONTRACT.md", "README.md", "pyproject.toml",
         "config.example.yaml", ".env.example", "frontend/dist")
TREES = ("backend", "tests", "frontend/dist")
CORE_MODULES = (
    "app",
    "main",
    "config",
    "db",
    "service",
    "gateways",
    "models",
    "agent_service",
    "agiso",
    "dot_fulfillment",
    "telegram_forwarder",
)
ENTRY_ASSETS = re.compile(r"""(?:src|href)=["']/assets/([\w.-]+\.(?:js|css))["']""")


def _member(member: tarfile.TarInfo, target: str) -> tarfile.TarInfo:
    path = PurePosixPath(member.name)
    if (path.is_absolute() or ".." in path.parts or "\\" in member.name
            or not (member.isdir() or member.isfile())
            or not (str(path) in ITEMS or any(path.is_relative_to(tree) for tree in TREES))):
        raise ValueError(f"Unexpected release member: {member.name}")
    return tarfile.data_filter(member, target)


def validate(stage: Path) -> None:
    dist = stage / "frontend/dist"
    for name in CORE_MODULES:
        source = stage / "backend" / f"{name}.py"
        if not source.is_file() or not source.stat().st_size:
            raise ValueError(f"Missing backend/{name}.py")
    for module in (stage / "backend").rglob("*.py"):
        compile(module.read_bytes(), str(module), "exec")
    html = (dist / "index.html").read_text(encoding="utf-8")
    refs = set(ENTRY_ASSETS.findall(html))
    if not any(name.endswith(".js") for name in refs):
        raise ValueError("No frontend entry script")
    # Vite emits lazy imports as ./chunk.js and preload lists as assets/chunk.js.
    assets = dist / "assets"
    for bundle in assets.glob("*.js"):
        refs.update(re.findall(r"""["'](?:\./|/?assets/)([\w.-]+\.(?:js|css))["']""",
                               bundle.read_text(encoding="utf-8")))
    for name in refs:
        if not (assets / name).is_file() or not (assets / name).stat().st_size:
            raise ValueError(f"Missing frontend asset: {name}")


def prepare_permissions(stage: Path) -> None:
    for entry in stage.rglob("*"):
        shutil.chown(entry, user="plan2", group="plan2")
        entry.chmod(0o755 if entry.is_dir() else 0o644)


# Run under the service account so SQLite sidecars never become root-owned.
# Hold the write reservation until systemd has stopped the old process. This
# also covers older releases that cannot cooperate with a maintenance flag.
_DRAIN_GUARD = """
import sqlite3, sys
db = sqlite3.connect(sys.argv[1], uri=True, timeout=10)
try:
    db.execute("BEGIN IMMEDIATE")
    print(db.execute("SELECT COUNT(*) FROM codes WHERE status='purchasing'").fetchone()[0], flush=True)
    sys.stdin.read()
finally:
    db.close()
"""


def stop_when_drained(root: Path, service: str, force: bool) -> None:
    uri = (root / "data/redeem.sqlite3").resolve().as_uri() + "?mode=rw"
    stop_requested = False
    try:
        with subprocess.Popen(
            [sys.executable, "-I", "-c", _DRAIN_GUARD, uri],
            user="plan2", group="plan2", extra_groups=[], text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        ) as guard:
            count = guard.stdout.readline().strip()
            if not count.isdecimal() or guard.poll() is not None:
                raise RuntimeError("Could not establish final purchase guard")
            if int(count) and not force:
                raise RuntimeError("New purchasing orders appeared during staging. Retry after they drain.")
            if int(count):
                print("WARNING: forcing stop with active purchases.", file=sys.stderr)
            stop_requested = True
            subprocess.run(["systemctl", "stop", service], check=True)
            if guard.poll() is not None:
                raise RuntimeError("Lost purchase guard while stopping service")
    except BaseException:
        # The stop job may have completed even if systemctl or the guard
        # failed. Release SQLite first, then start the unchanged tree. A
        # pre-stop refusal (including an in-flight order) must do nothing.
        if stop_requested:
            try:
                subprocess.run(["systemctl", "start", service], check=True)
            except (OSError, subprocess.CalledProcessError) as exc:
                print(f"Failed to start unchanged service: {exc}", file=sys.stderr)
        raise


def replace_release(root: Path, archive: Path, restart: Callable[[], None],
                    stop: Callable[[], None]) -> None:
    """Keep the prior tree on the same filesystem until the new service is healthy."""
    if (root / "frontend").is_symlink():
        raise ValueError("Refusing to replace a linked frontend directory")
    work = Path(tempfile.mkdtemp(dir=root, prefix=".release-"))
    stage, old = work / "new", work / "old"
    preserve = False
    try:
        with tarfile.open(archive, "r:gz") as package:
            package.extractall(stage, filter=_member)
        validate(stage)
        prepare_permissions(stage)
        (root / "frontend").mkdir(exist_ok=True, mode=0o755)
        (old / "frontend").mkdir(parents=True)
        saved, installed = [], []
        stop()
        startup_attempted = False
        try:
            for name in ITEMS:
                live = root / name
                if live.exists() or live.is_symlink():
                    live.rename(old / name)
                    saved.append(name)
                if (stage / name).exists():
                    (stage / name).rename(live)
                    installed.append(name)
            startup_attempted = True
            restart()
        except BaseException:
            preserve = True
            print(f"Release failed. Restoring previous files from {old}", file=sys.stderr)
            if startup_attempted:
                stop()
            for name in reversed(installed):
                (root / name).rename(stage / name)
            for name in reversed(saved):
                (old / name).rename(root / name)
            restart()
            preserve = False
            print("Previous release restored and verified.", file=sys.stderr)
            raise
    finally:
        if not preserve:
            shutil.rmtree(work)


def restart_and_check(root: Path, service: str) -> None:
    subprocess.run(["systemctl", "restart", service], check=True)
    dist = root / "frontend/dist"
    index = (dist / "index.html").read_bytes()
    assets = ENTRY_ASSETS.findall(index.decode("utf-8"))
    if not any(name.endswith(".js") for name in assets):
        raise RuntimeError("Missing frontend entry script")

    def fetch(path: str) -> bytes:
        return subprocess.check_output(["curl", "-fsS", "--max-time", "3",
                                        "http://127.0.0.1:8000" + path], stderr=subprocess.DEVNULL)

    for _ in range(10):
        try:
            health = json.loads(fetch("/api/v1/health"))
            poller = health.get("poller_health") if isinstance(health, dict) else None
            if (isinstance(poller, dict) and poller.get("alive") is True
                    and health.get("status") == "ok" and health.get("execution_mode") == "live"
                    and fetch("/") == index
                    and all(fetch("/assets/" + name) == (dist / "assets" / name).read_bytes() for name in assets)
                    and subprocess.run(["systemctl", "is-active", "--quiet", service]).returncode == 0):
                print("Service live, poller running, frontend entry and assets verified.")
                return
        except (ValueError, subprocess.CalledProcessError):
            pass
        time.sleep(1)
    raise RuntimeError(f"Health verification failed for {service}")


if __name__ == "__main__":
    app_dir, archive_path, service_name, force = sys.argv[1:]
    root = Path(app_dir)
    replace_release(root, Path(archive_path), lambda: restart_and_check(root, service_name),
                    lambda: stop_when_drained(root, service_name, force == "1"))
