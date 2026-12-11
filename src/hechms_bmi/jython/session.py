# A long-lived HEC-HMS session, run inside HEC-HMS's own JVM: hms.Hms -s session.py
#
# This file is Jython 2.7 (HEC-HMS's scripting language), not CPython. It reads one JSON command a line on stdin
# and answers each with one line on stdout, prefixed with MARK so HEC-HMS's own messages on stdout are skipped.
# It uses only HEC's published API: hms.model.Project (open, computeRun, closeProject) and HEC's Java DSS library
# (hec.heclib.dss.HecDss), the one HEC-DSSVue scripts use.
#
# A series' times and values go through a binary file named by the command ("data"): times as big-endian 32-bit
# ints, then values as big-endian doubles, copied to and from Java's own arrays with java.nio, never as Python
# numbers or JSON. A read writes one series at a time to the file, so it holds no more than one series in memory.
# Without "data" a command carries the series in its JSON line, as before 0.2.1.
import sys
import json
import time
import traceback

import jarray
from java.io import FileInputStream, FileOutputStream
from java.nio import ByteBuffer

from hms.model import Project
from hec.heclib.dss import HecDss
from hec.io import TimeSeriesContainer

MARK = "@@HECHMS_BMI "
UNDEFINED = -3.4028234663852886e38


def reply(obj):
    sys.stdout.write(MARK + json.dumps(obj) + "\n")
    sys.stdout.flush()


def compute(msg):
    t = time.time()
    p = Project.open(msg["hms"])
    try:
        p.computeRun(msg["run"])
    finally:
        p.closeProject()
    return {"seconds": time.time() - t}


def catalog(msg):
    d = HecDss.open(msg["dss"])
    try:
        return {"paths": [str(p) for p in d.getCatalogedPathnames()]}
    finally:
        d.done()


def _series(tsc):
    vals = []
    for v in tsc.values:
        vals.append(None if v <= UNDEFINED * 0.99 else float(v))
    return {"times": [int(t) for t in tsc.times], "values": vals, "units": str(tsc.units),
            "type": str(tsc.type), "interval": int(tsc.interval)}


def _drain(channel, buf):
    buf.rewind()
    while buf.hasRemaining():
        channel.write(buf)


def _fill(channel, buf):
    while buf.hasRemaining():
        if channel.read(buf) < 0:
            raise IOError("series file ended early")
    buf.flip()


def _put(channel, tsc):
    """Append a series' times and values, straight from its Java arrays."""
    t, v = tsc.times, tsc.values
    bt = ByteBuffer.allocate(4 * len(t))
    bt.asIntBuffer().put(t)
    _drain(channel, bt)
    bv = ByteBuffer.allocate(8 * len(v))
    bv.asDoubleBuffer().put(v)
    _drain(channel, bv)
    return {"nt": len(t), "nv": len(v), "units": str(tsc.units), "type": str(tsc.type),
            "interval": int(tsc.interval)}


def read(msg):
    """Time series, each path condensed (D part blank) or not; non-time-series records are left out. With "start"
    and "end" (HEC-DSS's "01JAN1970 0100"), only that time window; otherwise the whole series. With "data", the
    series go to that file one after another and the answer lists [path, layout] in file order."""
    d = HecDss.open(msg["dss"])
    data = msg.get("data")
    out = FileOutputStream(data) if data else None
    layout, inline = [], {}
    try:
        for path in msg["paths"]:
            if msg.get("start"):
                rec = d.get(path, msg["start"], msg["end"])
            else:
                rec = d.get(path, True)
            if isinstance(rec, TimeSeriesContainer) and rec.values is not None:
                if out is not None:
                    layout.append([path, _put(out.getChannel(), rec)])
                else:
                    inline[path] = _series(rec)
            rec = None  # let the series go before the next is read
    finally:
        if out is not None:
            out.close()
        d.done()
    return {"series": layout if data else inline}


def write(msg):
    """One regular time series: times in HEC minutes (since 31 Dec 1899 00:00), values, units, type; the times and
    values from the file "data" (n of each) or inline ("times", "values", None for missing)."""
    tsc = TimeSeriesContainer()
    tsc.fullName = msg["path"]
    if msg.get("data"):
        n = int(msg["n"])
        times, values = jarray.zeros(n, "i"), jarray.zeros(n, "d")
        f = FileInputStream(msg["data"])
        try:
            ch = f.getChannel()
            bt, bv = ByteBuffer.allocate(4 * n), ByteBuffer.allocate(8 * n)
            _fill(ch, bt)
            _fill(ch, bv)
            if ch.read(ByteBuffer.allocate(1)) >= 0:
                raise IOError("series file is longer than %d values" % n)
        finally:
            f.close()
        bt.asIntBuffer().get(times)
        bv.asDoubleBuffer().get(values)
        tsc.times, tsc.values, tsc.numberValues = times, values, n
    else:
        tsc.times = msg["times"]
        tsc.values = [UNDEFINED if v is None else float(v) for v in msg["values"]]
        tsc.numberValues = len(msg["values"])
    tsc.units = msg["units"]
    tsc.type = msg["type"]
    tsc.setStoreAsDoubles(True)  # full precision: what is read back is what HEC-HMS takes
    d = HecDss.open(msg["dss"])
    try:
        d.put(tsc)
    finally:
        d.done()
    return {}


HANDLERS = {"compute": compute, "catalog": catalog, "read": read, "write": write}

reply({"ready": True})
while True:
    line = sys.stdin.readline()
    if not line:
        break
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except Exception:
        reply({"ok": False, "error": "not JSON: " + line[:200]})
        continue
    if msg.get("cmd") == "quit":
        reply({"ok": True})
        break
    try:
        res = HANDLERS[msg["cmd"]](msg)
        res["ok"] = True
        reply(res)
    except Exception:
        reply({"ok": False, "error": traceback.format_exc()})
    except:  # Java exceptions
        reply({"ok": False, "error": str(sys.exc_info()[1])})
