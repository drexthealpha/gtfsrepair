"""The warm validator JVM: built once, started once, and every run it cannot take goes cold."""

from __future__ import annotations

import hashlib
import os
import shutil
import socket
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from gtfsrepair.errors import ValidatorTimeoutError
from gtfsrepair.validator import runner, warm


@pytest.fixture(autouse=True)
def no_port(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv(warm.PORT_ENV, raising=False)
    yield
    os.environ.pop(warm.PORT_ENV, None)


def serving(reply: bytes | None) -> Iterator[int]:
    """A one-connection server on the loopback address that reads a line and sends `reply`."""
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]

    def answer() -> None:
        link, _ = listener.accept()
        with link:
            link.makefile("rb").readline()
            if reply is not None:
                link.sendall(reply)
            threading.Event().wait(0.2 if reply is not None else 2.0)

    thread = threading.Thread(target=answer, daemon=True)
    thread.start()
    yield port
    listener.close()


@pytest.fixture
def done() -> Iterator[int]:
    yield from serving(b"done SUCCESS\n")


@pytest.fixture
def silent() -> Iterator[int]:
    yield from serving(None)


def test_a_built_server_is_used_again(tmp_path: Path) -> None:
    jar = tmp_path / "validator.jar"
    digest = hashlib.sha256(warm.SOURCE.read_bytes()).hexdigest()[:12]
    built = tmp_path / f"warm-server-{digest}.jar"
    built.write_bytes(b"jar")
    assert warm.server_jar(jar) == built


def test_no_compiler_means_no_warm_jvm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    assert warm.server_jar(tmp_path / "validator.jar") is None
    assert warm.start(tmp_path / "validator.jar") is None


@pytest.mark.skipif(shutil.which("javac") is None, reason="needs a JDK")
def test_the_server_compiles_starts_and_validates(tmp_path: Path) -> None:
    jar = tmp_path / "validator.jar"
    shutil.copyfile(runner.jar_path(), jar)
    assert warm.start(jar)
    feed = Path(__file__).resolve().parents[2] / "web" / "warm.zip"
    out = tmp_path / "out"
    assert warm.run(["-i", str(feed), "-o", str(out), "-t", "2", "-svu"], 120)
    assert (out / "report.json").exists()


class Started:
    """A process whose first line is given."""

    def __init__(self, first: str) -> None:
        self.stdout = _Lines(first)
        self.killed = False

    def kill(self) -> None:
        self.killed = True


class _Lines:
    def __init__(self, first: str) -> None:
        self.first = first

    def readline(self) -> str:
        return self.first


def test_a_server_that_names_no_port_is_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = Started("Error: could not start\n")
    monkeypatch.setattr(warm, "server_jar", lambda _jar: tmp_path / "w.jar")
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: started)
    assert warm.start(tmp_path / "validator.jar") is None
    assert started.killed


def test_a_started_server_publishes_its_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(warm, "server_jar", lambda _jar: tmp_path / "w.jar")
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: Started("port 4321\n"))
    assert warm.start(tmp_path / "validator.jar") == 4321
    assert os.environ[warm.PORT_ENV] == "4321"


def test_with_no_server_a_run_goes_cold() -> None:
    assert not warm.run(["-h"], 1)


def test_a_server_that_is_gone_is_forgotten(monkeypatch: pytest.MonkeyPatch) -> None:
    gone = socket.create_server(("127.0.0.1", 0))
    port = gone.getsockname()[1]
    gone.close()
    monkeypatch.setenv(warm.PORT_ENV, str(port))
    assert not warm.run(["-h"], 1)
    assert warm.PORT_ENV not in os.environ


def test_a_finished_run_is_taken(done: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(warm.PORT_ENV, str(done))
    assert warm.run(["-h"], 5)


def test_a_run_past_its_time_times_out(silent: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(warm.PORT_ENV, str(silent))
    with pytest.raises(TimeoutError):
        warm.run(["-h"], 0.3)


def test_a_broken_connection_goes_cold(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken:
        def __enter__(self) -> Broken:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def settimeout(self, _seconds: float) -> None:
            return None

        def sendall(self, _data: bytes) -> None:
            raise ConnectionResetError

    monkeypatch.setenv(warm.PORT_ENV, "1")
    monkeypatch.setattr(socket, "create_connection", lambda *_a, **_k: Broken())
    assert not warm.run(["-h"], 1)


def test_the_runner_asks_the_warm_jvm_only_for_its_sizes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feed = tmp_path / "feed.zip"
    big = runner.ValidatorLimits("5g")
    assert runner._warm_report([], tmp_path, big, feed) is None
    small = runner.ValidatorLimits("768m")
    monkeypatch.setattr(warm, "run", lambda *_a: False)
    assert runner._warm_report([], tmp_path, small, feed) is None

    def late(*_args: Any) -> bool:
        raise TimeoutError

    monkeypatch.setattr(warm, "run", late)
    with pytest.raises(ValidatorTimeoutError):
        runner._warm_report([], tmp_path, small, feed)
    monkeypatch.setattr(warm, "run", lambda *_a: True)
    (tmp_path / "report.json").write_text('{"notices": []}', encoding="utf-8")
    found = runner._warm_report([], tmp_path, small, feed)
    assert found is not None
    assert found.errors == {}


def test_validate_returns_the_report_of_a_warm_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def warm_run(arguments: list[str], _seconds: float) -> bool:
        out = Path(arguments[arguments.index("-o") + 1])
        (out / "report.json").write_text('{"notices": []}', encoding="utf-8")
        return True

    monkeypatch.setattr(warm, "run", warm_run)
    monkeypatch.setattr(runner, "jar_path", lambda: tmp_path / "validator.jar")
    monkeypatch.setattr(shutil, "which", lambda _name: "java")
    feed = tmp_path / "feed.zip"
    feed.write_bytes(b"zip")
    found = runner.validate(feed, tmp_path / "out", runner.ValidatorLimits("768m"))
    assert found.errors == {}
