"""HEC-HMS's project files, read and edited as text.

A project is a folder of text files (``<name>.hms``, ``.basin``, ``.met``, ``.control``, ``.run``, ``.gage``),
each a list of blocks: a header line at the margin (``Run: 1970 simulation``), properties indented five spaces
(``     Control: Jan1-Jun30 1970``), and ``End:``. Edits here change one property in one block and leave every other
line as HEC-HMS wrote it.

Times: HEC-HMS writes dates as ``1 January 1970`` and times as ``01:00``. HEC-DSS counts time in minutes from
31 December 1899, 00:00.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

HEC_EPOCH = datetime(1899, 12, 31)
INDENT = "     "
_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"]


def hec_minutes(t: datetime) -> int:
    return int((t - HEC_EPOCH).total_seconds() // 60)


def from_hec_minutes(m: int) -> datetime:
    return HEC_EPOCH + timedelta(minutes=int(m))


def hms_date(t: datetime) -> str:
    return f"{t.day} {_MONTHS[t.month - 1]} {t.year}"


def hms_time(t: datetime) -> str:
    return f"{t.hour:02d}:{t.minute:02d}"


def dss_time(t: datetime) -> str:
    """HEC-DSS's time format, "01JAN1970 0100"."""
    return f"{t.day:02d}{_MONTHS[t.month - 1][:3].upper()}{t.year} {t.hour:02d}{t.minute:02d}"


_E_PARTS = {1: "1MIN", 2: "2MIN", 3: "3MIN", 4: "4MIN", 5: "5MIN", 6: "6MIN", 10: "10MIN", 12: "12MIN", 15: "15MIN",
            20: "20MIN", 30: "30MIN", 60: "1HOUR", 120: "2HOUR", 180: "3HOUR", 240: "4HOUR", 360: "6HOUR",
            480: "8HOUR", 720: "12HOUR", 1440: "1DAY"}


def dss_interval(minutes: int) -> str:
    """HEC-DSS's name for a regular interval (the pathname's E part)."""
    try:
        return _E_PARTS[int(minutes)]
    except KeyError:
        raise ValueError(f"HEC-DSS has no regular interval of {minutes} minutes") from None


def parse_hms_datetime(date: str, time: str) -> datetime:
    d = datetime.strptime(date.strip(), "%d %B %Y")
    hh, mm = (int(x) for x in time.strip().split(":"))
    return d + timedelta(hours=hh, minutes=mm)  # "24:00" is the next midnight


@dataclass
class Block:
    kind: str  # "Run", "Control", "Subbasin", ...
    name: str
    start: int  # line index of the header
    end: int  # line index of "End:"


def blocks(lines: list[str]) -> list[Block]:
    out, cur = [], None
    for i, line in enumerate(lines):
        if cur is None:
            m = re.match(r"^([A-Za-z][^:]*):\s?(.*)$", line)
            if m and not line.startswith(" "):
                cur = (m.group(1), m.group(2).rstrip(), i)
        elif re.match(r"^End\s*:", line):
            out.append(Block(cur[0], cur[1], cur[2], i))
            cur = None
    return out


def find_block(lines: list[str], kind: str, name: str | None = None) -> Block:
    found = [b for b in blocks(lines) if b.kind == kind and (name is None or b.name == name)]
    if len(found) != 1:
        raise KeyError(f"{len(found)} blocks '{kind}: {name}'")
    return found[0]


def get_prop(lines: list[str], block: Block, key: str) -> str | None:
    for line in lines[block.start + 1: block.end]:
        if line.startswith(INDENT + key + ":"):
            return line.split(":", 1)[1].strip()
    return None


def set_props(lines: list[str], kind: str, name: str | None, props: dict[str, str | None]) -> list[str]:
    """Set (or, with None, remove) top-level properties of one block; new ones go just before its End:."""
    lines = list(lines)
    for key, value in props.items():
        b = find_block(lines, kind, name)
        idx = [i for i in range(b.start + 1, b.end) if lines[i].startswith(INDENT + key + ":")]
        new = None if value is None else f"{INDENT}{key}: {value}".rstrip()
        if idx:
            if new is None:
                del lines[idx[0]]
            else:
                lines[idx[0]] = new
        elif new is not None:
            lines.insert(b.end, new)
    return lines


def edit_file(path: Path, kind: str, name: str | None, props: dict[str, str | None]) -> None:
    with open(path, newline="") as f:  # keep HEC-HMS's line endings (CRLF from Windows)
        text = f.read()
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = set_props(text.splitlines(), kind, name, props)
    with open(path, "w", newline="") as f:
        f.write(nl.join(lines) + nl)


@dataclass
class Project:
    """The files of one HEC-HMS project, by what the .hms file names."""

    hms: Path

    @classmethod
    def find(cls, folder_or_hms: str | Path) -> "Project":
        p = Path(folder_or_hms).resolve()
        if p.is_dir():
            found = sorted(p.glob("*.hms"))
            if len(found) != 1:
                raise FileNotFoundError(f"{len(found)} .hms files in {p}")
            p = found[0]
        return cls(p)

    @property
    def folder(self) -> Path:
        return self.hms.parent

    @property
    def name(self) -> str:
        return self.hms.stem

    def _component_file(self, kind: str, name: str) -> Path:
        lines = self.hms.read_text().splitlines()
        b = find_block(lines, kind, name)
        f = get_prop(lines, b, "Filename") or get_prop(lines, b, "FileName")
        if f is None:
            raise KeyError(f"no file for {kind}: {name}")
        return self.folder / f.replace("\\", "/")

    @property
    def gage_file(self) -> Path:
        return self.folder / f"{self.name}.gage"

    @property
    def run_file(self) -> Path:
        return self.folder / f"{self.name}.run"

    def run(self, run: str) -> dict[str, str]:
        lines = self.run_file.read_text().splitlines()
        b = find_block(lines, "Run", run)
        return {ln.split(":", 1)[0].strip(): ln.split(":", 1)[1].strip()
                for ln in lines[b.start + 1: b.end] if ":" in ln}

    def control_file(self, run: str) -> Path:
        return self._component_file("Control", self.run(run)["Control"])

    def basin_file(self, run: str) -> Path:
        return self._component_file("Basin", self.run(run)["Basin"])

    def met_file(self, run: str) -> Path:
        r = self.run(run)
        return self._component_file("Precipitation", r.get("Precip") or r["Meteorology"])

    def window(self, run: str) -> tuple[datetime, datetime, int]:
        """The run's control: start, end, and time step in minutes."""
        lines = self.control_file(run).read_text().splitlines()
        b = find_block(lines, "Control")
        g = lambda k: get_prop(lines, b, k)  # noqa: E731
        return (parse_hms_datetime(g("Start Date"), g("Start Time")),
                parse_hms_datetime(g("End Date"), g("End Time")), int(g("Time Interval")))

    def set_window(self, run: str, start: datetime, end: datetime) -> None:
        edit_file(self.control_file(run), "Control", None,
                  {"Start Date": hms_date(start), "Start Time": hms_time(start),
                   "End Date": hms_date(end), "End Time": hms_time(end)})

    def set_states(self, run: str, start_state: str | None, save_state: str | None, save_at: datetime | None,
                   dss_file: str | None = None) -> None:
        """Start the run from a saved state (or from the basin's initial conditions), and save one at a time.

        The keywords are the ones HEC-HMS 4.14 keeps in a run file (docs/hechms-notes.md).
        """
        props: dict[str, str | None] = {"Start State Name": start_state}
        if save_state is None:
            props.update({"Save State Type": "None", "Save State Name": None, "Save State Date": None,
                          "Save State Time": None})
        else:
            props.update({"Save State Type": "At Specified Time", "Save State Name": save_state,
                          "Save State Date": hms_date(save_at), "Save State Time": hms_time(save_at)})
        if dss_file is not None:
            props["DSS File"] = dss_file
        edit_file(self.run_file, "Run", run, props)

    def state_file(self, name: str) -> Path:
        return self.folder / "basinStates" / f"{name}.state"

    def repair_state(self, name: str) -> int:
        """Make a saved state one HEC-HMS 4.14 can read back; returns the number of lines changed.

        HEC-HMS writes ``State Change Time: null`` for a reservoir pump that has not switched yet, and then aborts,
        without a message, any run started from that state. Dropping the line lets it start, and the run then matches
        an unbroken one (docs/hechms-notes.md).
        """
        path = self.state_file(name)
        lines = path.read_text().splitlines(keepends=True)
        keep = [ln for ln in lines if ln.strip() != "State Change Time: null"]
        if len(keep) != len(lines):
            path.write_text("".join(keep))
        return len(lines) - len(keep)
