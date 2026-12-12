"""HEC-HMS, run headless as one long-lived session.

HEC-HMS is a Java program. HEC ships it for Windows, macOS (an x86-64 app; on Apple silicon it runs under Rosetta)
and Linux x86-64, each with its own Java runtime. Its documented scripting runs a Jython script inside its JVM
(``hms.Hms -s script.py``). Starting that JVM takes about 10 s under Rosetta, far longer than a day's compute, so the
wrapper starts it once and keeps it: ``jython/session.py`` takes commands on stdin (open a project, compute a run,
close it; read and write DSS records with HEC's Java DSS library) and answers on stdout.

Commands and answers are short JSON lines; a series' times and values go through a binary file in the session's own
temporary folder instead (``pack``/``unpack``), so a long series is never one huge line on a pipe or one huge string
in the JVM. HEC-DSS's native library prints to the same stdout through its own C buffer, which it flushes wherever
the buffer fills, so an answer can start in the middle of one of its lines: the engine looks for ``MARK`` anywhere.

``path`` is HEC-HMS's install: the ``HEC-HMS-4.x.app`` bundle on macOS, or the folder holding ``hms.jar``,
``jre/`` and ``lib/`` on Linux.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import tempfile
from collections import deque
from pathlib import Path

import numpy as np

MARK = "@@HECHMS_BMI "
UNDEFINED = -3.4028234663852886e38  # HEC-DSS's missing value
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


def pack(times, values) -> bytes:
    """One series for the session's write: times as big-endian 32-bit ints (HEC minutes, Java's int), then values as
    big-endian doubles, missing (None) as HEC-DSS's undefined value."""
    t = np.asarray([int(x) for x in times], dtype=np.int64)
    if len(t) and (t.min() < -2**31 or t.max() >= 2**31):
        raise ValueError("times must fit HEC-DSS's 32-bit minutes")
    v = np.asarray([UNDEFINED if x is None else float(x) for x in values], dtype=">f8")
    if len(v) != len(t):
        raise ValueError(f"{len(t)} times but {len(v)} values")
    return t.astype(">i4").tobytes() + v.tobytes()


def unpack(f, layout: list, arrays: bool = False) -> dict[str, dict]:
    """The session's read, from the binary file object ``f``: ``layout`` lists [path, {nt, nv, units, type,
    interval}] in the order the series are in the file (nt times, then nv values, as ``pack`` lays them out), read
    one series at a time. Values at or below HEC-DSS's undefined are missing: None in lists, or with ``arrays``, NaN
    in a float64 array (times then an int64 array)."""
    out = {}
    for path, meta in layout:
        meta = dict(meta)
        nt, nv = meta.pop("nt"), meta.pop("nv")
        tb, vb = f.read(4 * nt), f.read(8 * nv)
        if len(tb) != 4 * nt or len(vb) != 8 * nv:
            raise EngineError(f"read: the series file from HEC-HMS ended inside {path}")
        t = np.frombuffer(tb, ">i4").astype(np.int64)
        v = np.frombuffer(vb, ">f8").astype(np.float64)  # native order; the same doubles
        missing = v <= UNDEFINED * 0.99
        if arrays:
            v[missing] = np.nan
            out[path] = {"times": t, "values": v, **meta}
        else:
            vals = v.tolist()
            for i in np.flatnonzero(missing).tolist():
                vals[i] = None
            out[path] = {"times": t.tolist(), "values": vals, **meta}
        del tb, vb, t, v
    if f.read(1):
        raise EngineError("read: the series file from HEC-HMS is longer than its layout")
    return out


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
        self._tmp: Path | None = None  # the session's folder for series in transit
        self._tail: deque[str] = deque(maxlen=60)

    # -- the session -------------------------------------------------------------------------------------------
    def _scratch(self) -> Path:
        if self._tmp is None:
            self._tmp = Path(tempfile.mkdtemp(prefix="hechms-bmi-")).resolve()
        return self._tmp

    def _command(self) -> list[str]:
        lay = self.layout
        java = [str(lay["java"]), "-Djava.awt.headless=true", "-Xms32M", f"-Xmx{self.heap}",
                "-Djava.library.path=" + os.pathsep.join(map(str, lay["libpath"])),
                "-cp", os.pathsep.join(map(str, lay["cp"])), "hms.Hms", "-s", str(SESSION)]
        if self.runner == "native":
            return java
        cmd = ["docker", "run", "--rm", "-i", "--platform", "linux/amd64",
               "-v", f"{self.path}:{self.path}:ro", "-v", f"{SESSION.parent}:{SESSION.parent}:ro"]
        for m in [*self.mounts, self._scratch()]:  # the scratch folder, for series in transit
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
        self._cleanup()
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
            self._cleanup()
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
        self._cleanup()

    def _cleanup(self) -> None:
        if self._tmp is not None:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None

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
             end: str | None = None, arrays: bool = False) -> dict[str, dict]:
        """Series by path; with ``start`` and ``end`` (HEC-DSS times, "01JAN1970 0100"), only that window. Each is
        {"times": HEC minutes, "values": floats with None where missing, "units", "type", "interval": minutes}.
        With ``arrays``, "times" is an int64 numpy array and "values" a float64 one with NaN where missing: about a
        tenth of the memory of lists for long reads. The session streams the series to a file one at a time, so a
        long read needs no more of the JVM's heap than its longest series."""
        self.start()
        data = self._scratch() / "read.bin"
        try:
            res = self.call("read", dss=str(Path(dss).resolve()), paths=list(paths), start=start, end=end,
                            data=str(data))
            with open(data, "rb") as f:
                return unpack(f, res["series"], arrays)
        finally:
            data.unlink(missing_ok=True)

    def write(self, dss: str | os.PathLike, path: str, times: list[int], values: list[float | None],
              units: str, kind: str) -> None:
        """One regular series, stored as doubles: times in HEC minutes, values (None for missing)."""
        self.start()
        data = self._scratch() / "write.bin"
        buf = pack(times, values)
        data.write_bytes(buf)
        try:
            self.call("write", dss=str(Path(dss).resolve()), path=path, n=len(buf) // 12, units=units, type=kind,
                      data=str(data))
        finally:
            data.unlink(missing_ok=True)

    def __repr__(self) -> str:
        return f"Engine({str(self.path)!r}, runner={self.runner!r})"

