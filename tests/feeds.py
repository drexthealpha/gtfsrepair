"""Small feeds built in memory for the tests."""

from __future__ import annotations

import zipfile
from pathlib import Path

BASE: dict[str, str] = {
    "agency.txt": (
        "agency_id,agency_name,agency_url,agency_timezone,agency_lang\n"
        "A,Test Transit,https://example.com,America/Los_Angeles,en\n"
    ),
    "stops.txt": (
        "stop_id,stop_name,stop_lat,stop_lon,wheelchair_boarding\n"
        "S1,First,34.0000,-118.0000,1\n"
        "S2,Second,34.0100,-118.0000,1\n"
        "S3,Third,34.0200,-118.0000,1\n"
        "S4,Fourth,34.0300,-118.0000,1\n"
    ),
    "routes.txt": (
        "route_id,agency_id,route_short_name,route_long_name,route_type\n"
        "R1,A,1,Main Street,3\nR2,A,2,Side Street,3\n"
    ),
    "trips.txt": (
        "route_id,service_id,trip_id,direction_id,shape_id,block_id\n"
        "R1,WK,T1,0,SH,B1\nR1,WK,T2,0,SH,B1\nR2,WK,T3,0,SH,B2\n"
    ),
    "calendar.txt": (
        "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
        "WK,1,1,1,1,1,0,0,20261101,20270131\n"
    ),
    "shapes.txt": (
        "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence,shape_dist_traveled\n"
        "SH,34.0000,-118.0000,1,0\nSH,34.0100,-118.0000,2,1112\n"
        "SH,34.0200,-118.0000,3,2224\nSH,34.0300,-118.0000,4,3336\n"
    ),
    "feed_info.txt": (
        "feed_publisher_name,feed_publisher_url,feed_lang,feed_start_date,feed_end_date\n"
        "Test Transit,https://example.com,en,20261101,20270131\n"
    ),
}
DISTANCES = ("0", "1112", "2224", "3336")


def stop_times(starts: dict[str, int], distances: tuple[str, ...] = DISTANCES) -> str:
    """Build stop_times.txt: each trip starts at an hour and takes 30 minutes."""
    rows = [
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence,shape_dist_traveled,timepoint"
    ]
    for trip, hour in starts.items():
        for at in range(4):
            time = f"{hour:02}:{at * 10:02}:00"
            rows.append(f"{trip},{time},{time},S{at + 1},{at + 1},{distances[at]},1")
    return "\n".join(rows) + "\n"


def make_feed(path: Path, **changes: str) -> Path:
    """Write a valid feed with some files replaced; keys are file names without .txt."""
    files = BASE | {"stop_times.txt": stop_times({"T1": 8, "T2": 9, "T3": 8})}
    files |= {f"{name}.txt": text for name, text in changes.items()}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return path


BROKEN: dict[str, str] = {
    "stop_times": stop_times({"T1": 8, "T2": 9, "T3": 8}, ("0", "0", "2224", "3336")),
    "fare_attributes": ("fare_id,price,currency_type,payment_method,transfers\nF,2.00,USD,0,0\n"),
    "fare_rules": "fare_id,route_id\nF,R1\nF,R2\nF,R1\n",
}
"""A feed with duplicate_key 1 and decreasing_or_equal_stop_time_distance 3."""

OVERLAP: dict[str, str] = {
    "stop_times": stop_times({"T1": 8, "T2": 8, "T3": 8}),
}
"""A feed whose trips T1 and T2 share block B1 and overlap: T2 moves to block B1-2."""

CHOICE: dict[str, str] = {
    "calendar_dates": "service_id,date,exception_type\nWK,20261225,2\nWK,20261225,1\n",
}
"""A feed with two calendar_dates rows that share a key but differ: 2 candidates."""


def read_file(feed_zip: Path, name: str) -> str:
    """Return one file of a zip."""
    with zipfile.ZipFile(feed_zip) as archive:
        return archive.read(name).decode()
