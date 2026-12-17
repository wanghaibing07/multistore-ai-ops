"""Offline release tests. No network, real service, deployment root or user needed."""
from contextlib import closing, nullcontext
from importlib.util import module_from_spec, spec_from_file_location
import io
import json
import sqlite3
from pathlib import Path
import tarfile
from unittest.mock import Mock

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = spec_from_file_location("plan2_release", REPO / "scripts/plan2_release.py")
release = module_from_spec(spec)
spec.loader.exec_module(release)


def pack(path, files):
    with tarfile.open(path, "w:gz") as tar:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            data = content.encode()
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path


@pytest.fixture
def host(tmp_path, monkeypatch):
    root = tmp_path / "app"
    for name in ("backend/app.py", "backend/stale.py", "frontend/dist/index.html",
                 ".env", "data/private/example", ".venv/example"):
        target = root / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text("old")
    db_path = root / "data/redeem.sqlite3"
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("CREATE TABLE codes(status TEXT)")
    original_db = db_path.read_bytes()
    monkeypatch.setattr(release.shutil, "chown", Mock())
    files = {
        **{f"backend/{name}.py": "version = 2" for name in release.CORE_MODULES},
        "frontend/dist/index.html": '<script src="/assets/index.js"></script>',
        "frontend/dist/assets/index.js": 'import("./RedeemPage.js")',
        "frontend/dist/assets/RedeemPage.js": "export default 42",
        "README.md": "new",
    }
    yield root, tmp_path / "app-snapshot.tar.gz", files
    assert db_path.read_bytes() == original_db
    for name in (".env", "data/private/example", ".venv/example"):
        assert (root / name).read_text() == "old"
    assert not list(root.glob(".release-*"))


def assert_old(root):
    for name in ("backend/app.py", "backend/stale.py", "frontend/dist/index.html"):
        assert (root / name).read_text() == "old"
    assert not (root / "README.md").exists()


@pytest.mark.parametrize("fault", ["broken", "missing_service", "missing_entry", "missing_lazy", "permissions",
                                   "data", "escape", "syntax"])
def test_invalid_package_never_touches_live_tree(host, fault):
    root, archive, files = host
    if fault == "missing_service":
        del files["backend/service.py"]
    elif fault == "missing_entry":
        del files["frontend/dist/assets/index.js"]
    elif fault == "missing_lazy":
        del files["frontend/dist/assets/RedeemPage.js"]
    elif fault == "permissions":
        release.shutil.chown.side_effect = PermissionError()
    elif fault == "data":
        files["data/redeem.sqlite3"] = "forbidden"
    elif fault == "escape":
        files["backend/../../.env"] = "forbidden"
    elif fault == "syntax":
        files["backend/app.py"] = "invalid !"
    pack(archive, files)
    if fault == "broken":
        archive.write_bytes(b"broken")
    restart = Mock()
    with pytest.raises((tarfile.TarError, SyntaxError, ValueError, PermissionError)):
        release.replace_release(root, archive, restart, Mock())
    restart.assert_not_called()
    assert_old(root)


def test_failed_switch_restores_all_moved_files(host, monkeypatch):
    root, archive, files = host
    rename = Path.rename

    def fail_new_dist(self, target):
        if target == root / "frontend/dist" and "new" in self.parts:
            raise OSError("injected rename failure")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fail_new_dist)
    restart = Mock()
    with pytest.raises(OSError, match="injected"):
        release.replace_release(root, pack(archive, files), restart, Mock())
    restart.assert_called_once()
    assert_old(root)


def test_failed_health_check_restarts_previous_release_and_fails_command(host):
    root, archive, files = host
    versions = []

    def restart():
        versions.append((root / "backend/app.py").read_text())
        if len(versions) == 1:
            raise RuntimeError("unhealthy")

    with pytest.raises(RuntimeError, match="unhealthy"):
        release.replace_release(root, pack(archive, files), restart, Mock())
    assert versions == ["version = 2", "old"]
    assert_old(root)


def test_complete_switch_removes_stale_modules(host):
    root, archive, files = host
    restart = Mock()
    release.replace_release(root, pack(archive, files), restart, Mock())
    restart.assert_called_once()
    assert not (root / "backend/stale.py").exists()
    for name, text in files.items():
        assert (root / name).read_text() == text


def test_repository_bundle_resolves_all_referenced_assets():
    release.validate(REPO / "plan2_redeem_service")


def test_failed_restoration_keeps_workspace(host):
    root, archive, files = host
    restart = Mock(side_effect=RuntimeError("both failed"))
    stop = Mock()
    with pytest.raises(RuntimeError, match="both failed"):
        release.replace_release(root, pack(archive, files), restart, stop)
    assert restart.call_count == stop.call_count == 2
    assert_old(root)
    work, = root.glob(".release-*")
    assert (work / "new/backend/app.py").read_text() == "version = 2"
    release.shutil.rmtree(work)


def test_failed_health_does_not_remove_an_active_replacement(host):
    root, archive, files = host
    stop = Mock(side_effect=[None, RuntimeError("new purchase")])
    restart = Mock(side_effect=RuntimeError("unhealthy"))
    with pytest.raises(RuntimeError, match="new purchase"):
        release.replace_release(root, pack(archive, files), restart, stop)
    assert (root / "backend/app.py").read_text() == "version = 2"
    work, = root.glob(".release-*")
    assert (work / "old/backend/app.py").read_text() == "old"
    release.shutil.rmtree(work)


@pytest.fixture
def guards(monkeypatch):
    popen = release.subprocess.Popen
    processes = []

    def run_as_test_user(args, *, user, group, extra_groups, **kwargs):
        assert user == group == "plan2" and not extra_groups
        processes.append(popen(args, **kwargs))
        return processes[-1]

    monkeypatch.setattr(release.subprocess, "Popen", run_as_test_user)
    return processes


@pytest.mark.parametrize("inflight,force", [(True, False), (False, False), (True, True)])
def test_stop_serializes_with_new_claims(tmp_path, monkeypatch, guards, inflight, force):
    (tmp_path / "data").mkdir()
    db = sqlite3.connect(tmp_path / "data/redeem.sqlite3", timeout=0, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE codes(status TEXT)")
    if inflight:
        db.execute("INSERT INTO codes VALUES ('purchasing')")

    def stop(args, check):
        assert args == ["systemctl", "stop", "test"] and check
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            db.execute("INSERT INTO codes VALUES ('purchasing')")

    stopped = Mock(side_effect=stop)
    monkeypatch.setattr(release.subprocess, "run", stopped)
    if inflight and not force:
        with pytest.raises(RuntimeError, match="New purchasing"):
            release.stop_when_drained(tmp_path, "test", force)
        stopped.assert_not_called()
    else:
        release.stop_when_drained(tmp_path, "test", force)
        stopped.assert_called_once()
    db.execute("INSERT INTO codes VALUES ('purchasing')")
    db.close()


@pytest.mark.parametrize("count", ["", "0\n"])
def test_unavailable_guard_never_stops_or_starts(tmp_path, monkeypatch, count):
    guard = Mock(stdout=io.StringIO(count))
    guard.poll.return_value = 1
    monkeypatch.setattr(release.subprocess, "Popen", Mock(return_value=nullcontext(guard)))
    run = Mock()
    monkeypatch.setattr(release.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="establish final purchase guard"):
        release.stop_when_drained(tmp_path, "test", True)
    run.assert_not_called()


@pytest.mark.parametrize("fault", ["guard_lost", "stop_failed", "stop_and_start_failed"])
def test_failed_stop_unlocks_before_start_and_aborts_switch(host, monkeypatch, guards, fault, capsys):
    root, archive, files = host
    actions = []
    restart = Mock()
    stop_error = release.subprocess.CalledProcessError(1, ["systemctl", "stop", "test"])

    def systemctl(args, check):
        assert check
        assert_old(root)
        with closing(sqlite3.connect(root / "data/redeem.sqlite3", timeout=0)) as db:
            if args == ["systemctl", "stop", "test"]:
                with pytest.raises(sqlite3.OperationalError, match="locked"):
                    db.execute("BEGIN IMMEDIATE")
                actions.append(args)
                if fault == "guard_lost":
                    guards[0].stdin.close()
                    guards[0].wait(timeout=5)
                    return
                raise stop_error
            db.execute("BEGIN IMMEDIATE")
            actions.append(args)
            if fault == "stop_and_start_failed":
                raise OSError("injected start failure")

    monkeypatch.setattr(release.subprocess, "run", systemctl)
    with pytest.raises((RuntimeError, release.subprocess.CalledProcessError)) as caught:
        release.replace_release(root, pack(archive, files), restart,
                                lambda: release.stop_when_drained(root, "test", False))
    assert actions == [["systemctl", "stop", "test"], ["systemctl", "start", "test"]]
    if fault == "guard_lost":
        assert "Lost purchase guard" in str(caught.value)
    else:
        assert caught.value is stop_error
    if fault == "stop_and_start_failed":
        assert "injected start failure" in capsys.readouterr().err
    restart.assert_not_called()
    assert_old(root)


@pytest.mark.parametrize("fault", ["dry_run", "stopped", "asset", "ok"])
def test_restart_checks_production_mode_poller_and_entry_assets(host, monkeypatch, fault):
    root, _, files = host
    for name, contents in files.items():
        (root / name).parent.mkdir(exist_ok=True, parents=True)
        (root / name).write_text(contents)
    health = {"status": "ok", "execution_mode": "dry_run" if fault == "dry_run" else "live",
              "poller_health": {"alive": fault != "stopped"}}

    def fetch(cmd, **kwargs):
        path = cmd[-1].split(":8000")[1]
        if path == "/api/v1/health":
            return json.dumps(health).encode()
        if path == "/":
            return files["frontend/dist/index.html"].encode()
        assert path == "/assets/index.js"
        return b"wrong" if fault == "asset" else files["frontend/dist/assets/index.js"].encode()

    monkeypatch.setattr(release.subprocess, "check_output", fetch)
    monkeypatch.setattr(release.subprocess, "run", Mock(return_value=Mock(returncode=0)))
    monkeypatch.setattr(release.time, "sleep", Mock())
    if fault == "ok":
        release.restart_and_check(root, "test")
    else:
        with pytest.raises(RuntimeError, match="Health verification"):
            release.restart_and_check(root, "test")
