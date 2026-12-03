"""One warm JVM for the validator, so each run after the first skips a cold start.

WarmServer.java runs the command line of gtfs-validator 9.0.0 (the same steps as its Main) once
per connection, in one JVM that stays up. The job's process starts it and puts its port in
GTFSREPAIR_WARM_PORT, which the early process inherits. Any run it cannot take goes to the
command line in a new JVM, as before.
"""

from __future__ import annotations

import atexit
import contextlib
import hashlib
import os
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

PORT_ENV = "GTFSREPAIR_WARM_PORT"
SOURCE = Path(__file__).with_name("WarmServer.java")
MAIN = "org.mobilitydata.gtfsvalidator.cli.WarmServer"
HEAP = "4g"
"""Room for an input and an output of the size classes it takes, validated at once."""
CONNECT_S = 5.0


def server_jar(jar: Path) -> Path | None:
    """Return the compiled server beside the validator JAR, compiling it once if javac is there."""
    digest = hashlib.sha256(SOURCE.read_bytes()).hexdigest()[:12]
    built = jar.with_name(f"warm-server-{digest}.jar")
    if built.exists():
        return built
    javac, tool = shutil.which("javac"), shutil.which("jar")
    if javac is None or tool is None:
        return None
    with tempfile.TemporaryDirectory() as work:
        compile_it = [javac, "-cp", str(jar), "-d", work, str(SOURCE)]
        subprocess.run(compile_it, check=True, capture_output=True)  # noqa: S603 - fixed tools
        part = built.with_name(f"{built.name}.{os.getpid()}.part")
        pack = [tool, "cf", str(part), "-C", work, "."]
        subprocess.run(pack, check=True, capture_output=True)  # noqa: S603 - fixed tools
        part.replace(built)
    return built


def start(jar: Path) -> int | None:
    """Start the warm JVM and publish its port; None when the server cannot be built."""
    built = server_jar(jar)
    java = shutil.which("java")
    if built is None or java is None:
        return None
    command = [java, f"-Xmx{HEAP}", "-cp", os.pathsep.join([str(jar), str(built)]), MAIN]
    server = subprocess.Popen(  # noqa: S603 - fixed program, paths made by this system
        command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
    )
    atexit.register(server.kill)
    first = server.stdout.readline() if server.stdout else ""
    if not first.startswith("port "):
        server.kill()
        return None
    port = int(first.split()[1])
    os.environ[PORT_ENV] = str(port)
    return port


def run(arguments: list[str], seconds: float) -> bool:
    """Run the validator in the warm JVM; False when no warm JVM took the run.

    A run past `seconds` raises TimeoutError, as a run on the command line would time out.
    """
    port = os.environ.get(PORT_ENV)
    if not port:
        return False
    try:
        link = socket.create_connection(("127.0.0.1", int(port)), timeout=CONNECT_S)
    except (OSError, ValueError):
        with contextlib.suppress(KeyError):
            del os.environ[PORT_ENV]
        return False
    with link:
        link.settimeout(seconds)
        try:
            link.sendall(("\t".join(arguments) + "\n").encode("utf-8"))
            with link.makefile(encoding="utf-8") as reply:
                answer = reply.readline()
        except TimeoutError:
            raise
        except OSError:
            return False
    return answer.startswith("done ")
