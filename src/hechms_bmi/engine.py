"""HEC-HMS, run headless as one long-lived session.

HEC-HMS is a Java program. HEC ships it for Windows, macOS (an x86-64 app; on Apple silicon it runs under Rosetta)
and Linux x86-64, each with its own Java runtime. Its documented scripting runs a Jython script inside its JVM
(``hms.Hms -s script.py``). Starting that JVM takes about 10 s under Rosetta, far longer than a day's compute, so the
wrapper starts it once and keeps it: ``jython/session.py`` takes commands on stdin (open a project, compute a run,
close it; read and write DSS records with HEC's Java DSS library) and answers on stdout.

HEC-DSS's native library prints to the same stdout through its own C buffer, which it flushes wherever the buffer
fills, so an answer can start in the middle of one of its lines: the engine looks for ``MARK`` anywhere.

``path`` is HEC-HMS's install: the ``HEC-HMS-4.x.app`` bundle on macOS, or the folder holding ``hms.jar``,
``jre/`` and ``lib/`` on Linux.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from collections import deque
from pathlib import Path

MARK = "@@HECHMS_BMI "
SESSION = Path(__file__).with_name("jython") / "session.py"
DEFAULT_IMAGE = "ubuntu:22.04"  # HEC-HMS 4.14's Linux libraries need glibc 2.29 or later


class EngineError(RuntimeError):
    pass


def _layout(path: Path) -> dict:
    """Java, classpath, native library path and environment for an HEC-HMS install."""
    if path.suffix == ".app" or (path / "Contents" / "Resources" / "hms.jar").is_file():
        c = path / "Contents"
        r = c / "Resources"
        return {"kind": "macos", "java": r / "jre" / "Contents" / "Home" / "bin" / "java",
                "cp": [r / "hms.jar", f"{r / 'lib'}/*"], "libpath": [c / "Frameworks"],
                "env": {"DYLD_FALLBACK_LIBRARY_PATH": str(c / "Frameworks"),
                        "GDAL_DATA": str(r / "bin" / "gdal-data"), "PROJ_LIB": str(r / "bin" / "projlib")}}
    if (path / "hms.jar").is_file():
        b = path / "bin"
        return {"kind": "linux", "java": path / "jre" / "bin" / "java",
                "cp": [f"{path}/*", f"{path / 'lib'}/*", f"{path / 'lib' / 'hec'}/*"],
                "libpath": [b, b / "gdal", b / "javaHeclib"],
                "env": {"GDAL_DATA": str(b / "gdal" / "gdal-data"), "PROJ_LIB": str(b / "gdal" / "proj"),
                        "LD_LIBRARY_PATH": f"{b}:{b / 'gdal'}:{b / 'javaHeclib'}"}}
    raise FileNotFoundError(f"no HEC-HMS at {path}: give the HEC-HMS-4.x.app bundle or the Linux folder with hms.jar")


def split_reply(line: str) -> tuple[str, dict | None]:
    """A line of the session's stdout: (HEC-HMS's own text on it, the session's answer or None). The answer can follow
    text HEC-DSS's C library left without a newline."""
    i = line.find(MARK)
    if i < 0:
        return line, None
    return line[:i], json.loads(line[i + len(MARK):])


class Engine:
    """One HEC-HMS session. ``runner``: ``"native"`` (HEC's build for this platform), ``"docker"`` (HEC's Linux build
    in an x86-64 container), or ``"auto"`` (native where HEC ships a build: macOS, Linux x86-64). ``heap`` caps the
    JVM's memory (Java's own default is a quarter of the machine's). ``mounts``: folders a container must see (the
    projects), mounted at the same paths."""

    def __init__(self, path: str | os.PathLike, runner: str = "auto", image: str = DEFAULT_IMAGE,
                 mounts: list[str | os.PathLike] = (), heap: str = "2g"):
        self.path = Path(path).expanduser().resolve()
        self.layout = _layout(self.path)
        system, machine = platform.system(), platform.machine()
        native_ok = (self.layout["kind"] == "macos" and system == "Darwin") or (
            self.layout["kind"] == "linux" and system == "Linux" and machine in ("x86_64", "AMD64"))
        if runner == "auto":
            runner = "native" if native_ok else "docker"
        if runner not in ("native", "docker"):
            raise ValueError(f"runner must be native, docker or auto, not {runner!r}")
        if runner == "native" and not native_ok:
            raise EngineError(f"HEC-HMS's {self.layout['kind']} build does not run natively on {system} {machine}")
        if runner == "docker" and (self.layout["kind"] != "linux" or shutil.which("docker") is None):
            raise EngineError("runner \"docker\" needs Docker on the PATH and HEC-HMS's Linux build")
        self.runner, self.image, self.heap = runner, image, heap
        self.mounts = [Path(m).resolve() for m in mounts]
        self._proc: subprocess.Popen | None = None
        self._tail: deque[str] = deque(maxlen=60)

    # -- the session -------------------------------------------------------------------------------------------
    def _command(self) -> list[str]:
        lay = self.layout
        java = [str(lay["java"]), "-Djava.awt.headless=true", "-Xms32M", f"-Xmx{self.heap}",
                "-Djava.library.path=" + os.pathsep.join(map(str, lay["libpath"])),
                "-cp", os.pathsep.join(map(str, lay["cp"])), "hms.Hms", "-s", str(SESSION)]
        if self.runner == "native":
            return java
        cmd = ["docker", "run", "--rm", "-i", "--platform", "linux/amd64",
               "-v", f"{self.path}:{self.path}:ro", "-v", f"{SESSION.parent}:{SESSION.parent}:ro"]
        for m in self.mounts:
            cmd += ["-v", f"{m}:{m}"]
        for k, v in lay["env"].items():
            cmd += ["-e", f"{k}={v}"]
        return cmd + [self.image] + java

    def start(self) -> None:
        if self._proc is not None:
            return
        env = None
        if self.runner == "native":
            env = dict(os.environ, **self.layout["env"])
        self._proc = subprocess.Popen(self._command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)
        self._read()  # {"ready": true}

    def _read(self) -> dict:
        assert self._proc is not None and self._proc.stdout is not None
        for line in self._proc.stdout:
            text, res = split_reply(line)
            if text.strip():
                self._tail.append(text.rstrip())
            if res is not None:
                return res
        code = self._proc.wait()
        self._proc = None
        raise EngineError(f"HEC-HMS exited ({code}):\n" + "\n".join(self._tail))

    def call(self, cmd: str, **kw) -> dict:
        self.start()
        assert self._proc is not None and self._proc.stdin is not None
        self._tail.clear()
        self._proc.stdin.write(json.dumps(dict(cmd=cmd, **kw)) + "\n")
        self._proc.stdin.flush()
        res = self._read()
        if not res.pop("ok", False):
            raise EngineError(f"{cmd} failed: {res.get('error')}\n" + "\n".join(self._tail))
        return res

    @property
    def messages(self) -> list[str]:
        """HEC-HMS's own console lines during the last call."""
        return list(self._tail)

    def close(self) -> None:
        if self._proc is None:
            return
        try:
            self.call("quit")
        except EngineError:
            pass
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()  # this process only, by its own handle

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.close()

    # -- commands ----------------------------------------------------------------------------------------------
    def compute(self, hms_file: str | os.PathLike, run: str) -> float:
        """Open the project, compute one simulation run, close the project without saving; returns seconds."""
        return self.call("compute", hms=str(Path(hms_file).resolve()), run=run)["seconds"]

    def catalog(self, dss: str | os.PathLike) -> list[str]:
        return self.call("catalog", dss=str(Path(dss).resolve()))["paths"]

    def read(self, dss: str | os.PathLike, paths: list[str], start: str | None = None,
             end: str | None = None) -> dict[str, dict]:
        """Series by path; with ``start`` and ``end`` (HEC-DSS times, "01JAN1970 0100"), only that window."""
        return self.call("read", dss=str(Path(dss).resolve()), paths=list(paths), start=start, end=end)["series"]

    def write(self, dss: str | os.PathLike, path: str, times: list[int], values: list[float | None],
              units: str, kind: str) -> None:
        self.call("write", dss=str(Path(dss).resolve()), path=path, times=list(map(int, times)),
                  values=[None if v is None else float(v) for v in values], units=units, type=kind)

    def __repr__(self) -> str:
        return f"Engine({str(self.path)!r}, runner={self.runner!r})"

