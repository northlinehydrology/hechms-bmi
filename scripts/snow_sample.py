"""HEC's Tifton sample with snow: a test project for temperature-index snowmelt, a temperature gage and ET inputs.

None of HEC's samples has snow (docs/restart-tests.md), so this builds one from a copy of Tifton, the way a user
would in HEC-HMS: the subbasin gets temperature-index snowmelt in two elevation bands, the met model gets air
temperature from a gage, and its ET comes either from Hamon (computed from that temperature) or from an ET gage.
The spellings are HEC-HMS 4.14's own, each found by experiment (docs/hechms-notes.md, "Snow, temperature and ET").

Tifton is in Georgia; its temperature here is invented: a winter that starts well below freezing and warms 0.3 F a
day, with a 9 F daily swing, so Tifton's January and February rain builds a snowpack that melts through late February
and March. The potential ET for the gage variant is invented too. Neither stands for any real place.

    from snow_sample import make_snowy
    make_snowy(project, engine, et="hamon")   # or et="gage"
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

from hechms_bmi.project import Project, edit_file, hec_minutes

RUN = "1970 simulation"
TEMP_PATH = "/SNOW-TEST/THERMO/TEMPERATURE//1HOUR/INVENTED/"
PET_PATH = "/SNOW-TEST/PET/ET-POTENTIAL//1HOUR/INVENTED/"
DSS = "snow_inputs.dss"

# temperature-index snowmelt on the subbasin (basin model), two elevation bands; English units (F, in, ft)
SNOW = """     Begin Snow: Temperature Index
     Base Temperature: 32
     Snow vs Rain Temperature: 34
     Dry Melt Rain Rate Limit: 0.1
     Cold Content ATI Snow Rate Limit: 0.2
     Cold Content ATI Decay Factor: 0.5
     Melt Rate ATI Decay Factor: 0.98
     Liquid Water Holding Capacity: 4
     Ground Melt Method: Fixed Value
     Ground Melt Rate: 0.0
     Dry Melt Rate Method: Fixed Value
     Dry Melt Rate: 0.08
     Wet Melt Method: Fixed Value
     Rain Melt Rate: 0.12
     Lapse Rate: 0
     Elevation Band: Band 1
     Band Elevation: 300
     Percent of Subbasin: 60
     Snow Water Equivalent: 0
     Initial Cold Content: 0
     Liquid Water Content: 0
     Cold Content ATI: 32
     Melt Rate ATI: 0
     End Elevation Band:
     Elevation Band: Band 2
     Band Elevation: 500
     Percent of Subbasin: 40
     Snow Water Equivalent: 1.0
     Initial Cold Content: 0
     Liquid Water Content: 0
     Cold Content ATI: 32
     Melt Rate ATI: 0
     End Elevation Band:
     End Snow:

"""

GAGE = """
Gage: {name}
     Gage: {name}
     Gage Type: {kind}
     Reference Height Units: Feet
     Reference Height: 32808
     Data Source Type: External DSS
     Filename: {dss}
     Pathname: {path}
End:
"""

AIR_TEMPERATURE = """
     Begin Air Temperature: Gage
     Lapse Rate Method: None
     End Lapse Rate Method:
     Temperature Gage Name: Thermo
     End Air Temperature:
"""


def temperature(t: datetime) -> float:
    """The invented air temperature, deg F."""
    d = (t - datetime(1970, 1, 1)).total_seconds() / 86400
    return 18.0 + 0.3 * d + 9.0 * math.sin(2 * math.pi * (t.hour - 9) / 24)


def pet(t: datetime) -> float:
    """The invented potential ET over the hour ending at t, inches: 0.03 in a day in January to 0.2 in June, by day."""
    d = (t - datetime(1970, 1, 1)).total_seconds() / 86400
    daily = 0.03 + 0.17 * min(max(d, 0.0), 180.0) / 180.0
    return daily / 12.0 * max(0.0, math.sin(math.pi * (t.hour - 6) / 12)) if 6 < t.hour <= 18 else 0.0


def make_snowy(prj: Project, engine, et: str = "hamon") -> None:
    """Give a copy of Tifton snow, an air temperature gage and ET from Hamon (``et="hamon"``) or a gage
    (``et="gage"``). Writes the gages' series into ``snow_inputs.dss`` in the project."""
    if et not in ("hamon", "gage"):
        raise ValueError(f"et is hamon or gage, not {et!r}")
    a, b, _ = prj.window(RUN)
    hours = int((b - a).total_seconds() // 3600) + 48
    t0 = a - timedelta(hours=24)
    times = [t0 + timedelta(hours=h) for h in range(hours)]
    engine.write(prj.folder / DSS, TEMP_PATH, [hec_minutes(t) for t in times], [temperature(t) for t in times],
                 "DEG F", "INST-VAL")
    gages = GAGE.format(name="Thermo", kind="Temperature", dss=DSS, path=TEMP_PATH)
    if et == "gage":
        engine.write(prj.folder / DSS, PET_PATH, [hec_minutes(t) for t in times], [pet(t) for t in times],
                     "IN", "PER-CUM")
        gages += GAGE.format(name="PET", kind="Evapotranspiration", dss=DSS, path=PET_PATH)
    prj.gage_file.write_text(prj.gage_file.read_text() + gages)

    basin = prj.basin_file(RUN)
    text = basin.read_text()
    basin.write_text(text.replace("     Surface: Simple", SNOW + "     Surface: Simple", 1))
    if et == "hamon":  # Hamon needs the subbasin's place (Tifton, Georgia)
        edit_file(basin, "Subbasin", "74006", {"Latitude Degrees": "31.5", "Longitude Degrees": "-83.6"})

    met = prj.met_file(RUN)
    m = met.read_text()
    m = m.replace("     Air Temperature Method: None", "     Air Temperature Method: Gage", 1)
    method = "Hamon" if et == "hamon" else "Specified ET"
    m = re.sub(r"(?m)^     Evapotranspiration Method: .*$", f"     Evapotranspiration Method: {method}", m, count=1)
    params = "Hamon Coefficient: 0.0065\n" if et == "hamon" else ""
    m = re.sub(r"Evapotranspiration Method Parameters: .*\n(?:.*\n)*?End:\n",
               f"Evapotranspiration Method Parameters: {method}\n{params}End:\n\n"
               "Air Temperature Method Parameters: Gage\nEnd:\n", m, count=1)
    sub = "     Hamon Coefficient: 0.0065\n" if et == "hamon" else "     ET Gage: PET\n"
    m = re.sub(r"     Begin Et: .*\n(?:.*\n)*?     End Et:\n", f"     Begin ET: {method}\n{sub}     End ET:\n"
               + AIR_TEMPERATURE, m, count=1)
    met.write_text(m)
