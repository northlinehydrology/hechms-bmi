# A long-lived HEC-HMS session, run inside HEC-HMS's own JVM: hms.Hms -s session.py
#
# This file is Jython 2.7 (HEC-HMS's scripting language), not CPython. It reads one JSON command a line on stdin
# and answers each with one line on stdout, prefixed with MARK so HEC-HMS's own messages on stdout are skipped.
# It uses only HEC's published API: hms.model.Project (open, computeRun, closeProject) and HEC's Java DSS library
# (hec.heclib.dss.HecDss), the one HEC-DSSVue scripts use.
import sys
import json
import time
import traceback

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


def read(msg):
    """Time series, each path condensed (D part blank) or not; non-time-series records are left out. With "start"
    and "end" (HEC-DSS's "01JAN1970 0100"), only that time window; otherwise the whole series."""
    d = HecDss.open(msg["dss"])
    out = {}
    try:
        for path in msg["paths"]:
            if msg.get("start"):
                rec = d.get(path, msg["start"], msg["end"])
            else:
                rec = d.get(path, True)
            if isinstance(rec, TimeSeriesContainer) and rec.values is not None:
                out[path] = _series(rec)
    finally:
        d.done()
    return {"series": out}


def write(msg):
    """One regular time series: times in HEC minutes (since 31 Dec 1899 00:00), values, units, type."""
    tsc = TimeSeriesContainer()
    tsc.fullName = msg["path"]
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
