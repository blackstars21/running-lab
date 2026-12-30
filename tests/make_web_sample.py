"""Writes made-up runs for the web page into web/sample/, using the app's own reader and saver,
so the files are exactly what the app would save. Run: python -m tests.make_web_sample"""
import io
import math
import random
import shutil
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.test_tcx import load_app_functions

OUT = Path(__file__).resolve().parents[1] / "web" / "sample"


class NoGitHub:
    enabled = False
    read_failed = False

    def commit(self, changes, message):
        return False, "made-up data is never uploaded"


def gpx_or_tcx(start: datetime, minutes: float, kmh: float, outdoor: bool, hr: bool, seed: int, heat: float = 0.0) -> bytes:
    """A made-up watch file: a loop near Singapore's Bedok Reservoir, or a treadmill."""
    rng = random.Random(seed)
    points, dist = [], 0.0
    for s in range(int(minutes * 60) + 1):
        speed = kmh / 3.6 * (1 + 0.05 * math.sin(s / 90) + rng.uniform(-0.04, 0.04))
        dist += speed if s else 0
        beat = 128 + 22 * min(s / 600, 1) + s / 420 + rng.uniform(-2, 2) + heat
        fields = [f"<Time>{(start + timedelta(seconds=s)).isoformat()}</Time>",
                  f"<DistanceMeters>{dist:.1f}</DistanceMeters>",
                  f"<AltitudeMeters>{12 + 5 * math.sin(dist / 400):.1f}</AltitudeMeters>",
                  f"<Cadence>{round(86 - s / 1500 + rng.uniform(-1, 1))}</Cadence>"]
        if outdoor:
            turn = dist / 450
            fields.append(f"<Position><LatitudeDegrees>{1.341 + 0.004 * math.sin(turn):.6f}</LatitudeDegrees>"
                          f"<LongitudeDegrees>{103.925 + 0.006 * math.cos(turn) + 0.001 * math.sin(3 * turn):.6f}"
                          "</LongitudeDegrees></Position>")
        if hr:
            fields.append(f"<HeartRateBpm><Value>{beat:.0f}</Value></HeartRateBpm>")
        points.append(f"<Trackpoint>{''.join(fields)}</Trackpoint>")
    return ('<TrainingCenterDatabase><Activities><Activity Sport="Running"><Lap><Track>'
            + "".join(points) + "</Track></Lap></Activity></Activities></TrainingCenterDatabase>").encode()


# (days before 28 Dec 2026, UTC hour, minute, minutes, km/h, outdoor, heart rate)
PLAN = [
    (27, 22, 0, 32, 9.0, True, True),
    (24, 11, 30, 25, 10.5, False, True),
    (20, 23, 30, 55, 8.8, True, True),
    (17, 22, 10, 12, 9.5, True, False),
    (13, 22, 0, 40, 9.2, True, True),
    (9, 11, 0, 8, 8.0, False, True),      # warm-up on the treadmill ...
    (9, 11, 14, 28, 10.0, True, True),    # ... then outside: one run in two parts
    (6, 22, 30, 3, 9.0, True, True),
    (2, 22, 0, 65, 9.1, True, True),
    (0, 10, 45, 30, 9.6, False, True),
    (16, 22, 0, 35, 9.4, True, True),
    (11, 23, 0, 30, 8.9, True, True),
    (4, 22, 15, 38, 9.3, True, True),
]

# A made-up step test: (date, where, km/h, settled heart rate)
STEPS = [("2026-12-05", "Indoor", 9.0, 138), ("2026-12-05", "Indoor", 10.0, 148), ("2026-12-05", "Indoor", 11.0, 159),
         ("2026-12-12", "Outdoor", 9.0, 149), ("2026-12-12", "Outdoor", 10.0, 158), ("2026-12-12", "Outdoor", 11.0, 170)]


def build(folder: Path) -> list[dict]:
    app = load_app_functions()
    app["DATA_ROOT"] = folder
    store = app["ProfileStore"]("Ian", gh=NoGitHub())
    items = []
    for n, (back, hour, minute, minutes, kmh, outdoor, hr) in enumerate(PLAN):
        start = datetime(2026, 12, 28, hour, minute, tzinfo=timezone.utc) - timedelta(days=back)
        dew = [24.4, 23.1, 24.4, 25.6, 22.8, 24.4, 25.0][n % 7]
        heat = 1.5 * (dew - 24.4) if outdoor else 0.0  # muggier days, higher heart rate
        df, meta = app["parse_workout_bytes"](gpx_or_tcx(start, minutes, kmh, outdoor, hr, n, heat), f"made-up-{n + 1}.tcx")
        if outdoor:
            meta["weather"] = {"temp_c": 27.4, "rh_pct": 84.0, "dew_c": dew}
        if n == 9:
            meta["treadmill_kmh"] = 9.0  # a treadmill speed typed in by hand
        items.append((df, meta))
    store.add_runs(items)
    store.save_calibration([{"date": d, "env": e, "speed_kmh": v, "hr": h, "note": "made up"} for d, e, v, h in STEPS])
    store.unsent_path.unlink(missing_ok=True)
    return store.load_meta()


# Made-up gym routines: (exercise, warm-up kg, working kg, reps, sets). None = not recorded.
GYM = {
    "Push": [("Bench Press (Barbell)", 30, 55, 8, 3), ("Shoulder Press (Dumbbell)", None, 16, 10, 3),
             ("Triceps Rope Pushdown", None, 22, 12, 2), ("Chest Fly (Machine)", None, 35, 15, 2)],
    "Pull": [("Lat Pulldown (Cable)", 30, 50, 10, 3), ("Bent Over Row (Barbell)", None, 45, 8, 3),
             ("Pull Up", None, None, 6, 3), ("Bicep Curl (Dumbbell)", None, 10, 12, 2)],
    "Legs": [("Squat (Barbell)", 40, 70, 6, 3), ("Romanian Deadlift (Barbell)", None, 60, 10, 3),
             ("Leg Extension (Machine)", None, 40, 12, 2), ("Seated Calf Raise", None, 30, 12, 2),
             ("Plank", None, None, None, 2)],
}

HEVY_HEAD = "title,start_time,end_time,description,exercise_title,superset_id,exercise_notes,set_index,set_type,weight_kg,reps,distance_km,duration_seconds,rpe"


def hevy_csv() -> bytes:
    """Sixteen made-up weeks of gym, up to 27 Dec 2026, with a few things for Data problems to find."""
    lines, start = [HEVY_HEAD], datetime(2026, 9, 7, 18, 30)
    for week in range(16):
        for offset, name in ((0, "Push"), (2, "Pull"), (4, "Legs")):
            if week == 15 and name != "Push":
                continue  # a lighter last week, so some muscles run low
            when = f"{start + timedelta(days=week * 7 + offset):%d %b %Y, %H:%M}"
            moves = list(GYM[name])
            if week == 12 and name == "Legs":
                moves.append(("Made-up Sled Push", None, 50, 10, 2))  # in no muscle group
            for exercise, warm, kg, reps, sets in moves:
                if kg is not None:
                    kg = round(kg * (1 + week * 0.012) * 2) / 2
                    if week == 10 and exercise == "Leg Extension (Machine)":
                        kg *= 1.8  # a different machine
                done = ([("warmup", warm, 10)] if warm else []) + [("normal", kg, reps)] * sets
                for i, (kind, w, r) in enumerate(done):
                    lines.append(f'{name},"{when}",,,{exercise},,,{i},{kind},{"" if w is None else w},'
                                 f'{"" if r is None else r},,{60 if r is None else ""},')
    lines.append('Run day,"24 Dec 2026, 07:00",,,Running,,,0,normal,,,5,1800,')
    return "\n".join(lines).encode()


def strava_zip() -> io.BytesIO:
    """Made-up older runs, laid out like a Strava export."""
    rows, out = ["Activity Date,Activity Type,Distance,Filename"], io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        # (days before 28 Dec, minutes, km/h, outdoor, heart rate)
        runs = [(105, 30, 8.6, True, True), (98, 35, 8.8, True, True), (91, 40, 8.7, False, True),
                (84, 45, 8.9, True, True), (70, 50, 9.0, True, True), (63, 3, 8.0, True, True),
                (56, 30, 9.2, True, False), (49, 55, 9.0, True, True), (42, 60, 9.1, True, True), (35, 25, 9.5, False, True)]
        for n, (back, minutes, kmh, outdoor, hr) in enumerate(runs):
            start = datetime(2026, 12, 28, 22, 0, tzinfo=timezone.utc) - timedelta(days=back)
            name = f"activities/{9000 + n}.tcx"
            archive.writestr(name, gpx_or_tcx(start, minutes, kmh, outdoor, hr, 100 + n))
            rows.append(f'"{start:%b %d, %Y}, 10:00:00 PM",Run,{minutes / 60 * kmh:.2f},{name}')
        rows.append('"Nov 1, 2026, 7:00:00 AM",Run,5,')  # typed in by hand: no file to read
        rows.append('"Dec 20, 2026, 7:00:00 AM",Run,6.2,activities/9999.tcx')  # listed but the file is missing
        rows.append('"Nov 2, 2026, 7:00:00 AM",Ride,20,')
        archive.writestr("activities.csv", "\n".join(rows))
    out.seek(0)
    return out


def build_history(path: Path, hevy: bytes | None = None, strava: io.BytesIO | None = None) -> dict:
    """The history database, written by the app's own importers. Returns the app's functions, pointed at it."""
    app = load_app_functions()
    app["DB_PATH"] = path  # never the real my-data.db
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    app["import_strava_zip"](strava or strava_zip())
    app["import_hevy"](hevy or hevy_csv())
    return app


if __name__ == "__main__":
    shutil.rmtree(OUT, ignore_errors=True)
    print(f"{len(build(OUT))} made-up runs written to {OUT}")
    build_history(OUT / "ian" / "history.db")
    print("made-up history database written too")
