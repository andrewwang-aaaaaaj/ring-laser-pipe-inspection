"""Send timed ring images to 3D scaner 2.2 over a trusted LAN.

Folder replay uses the Python standard library. The optional camera mode needs
OpenCV. An existing acquisition program can call send_frame() directly.
"""
import argparse
import bisect
import csv
import math
import re
import socket
import time
from pathlib import Path

AXES = ("ax", "ay", "az", "gx", "gy", "gz")
MAX_IMAGE = 8 * 1024 * 1024


def send_frame(connection, encoded, t_s, imu=None, z_mm=None):
    """Send a JPEG/PNG/BMP. imu is (ax, ay, az, gx, gy, gz) in m/s² and rad/s."""
    if not 0 < len(encoded) <= MAX_IMAGE:
        raise ValueError("Image must be between 1 B and 8 MiB")
    fields = [float(t_s)]
    if imu is not None:
        if len(imu) != 6:
            raise ValueError("Expected six IMU values")
        fields.extend(map(float, imu))
    if z_mm is not None:
        fields.append(float(z_mm))
    if not all(math.isfinite(v) for v in fields):
        raise ValueError("All sensor fields must be finite")
    head = str(len(encoded)) + "," + ",".join(format(v, ".17g") for v in fields)
    connection.sendall((head + "\n").encode("ascii"))
    connection.sendall(encoded)


def stamp(row):
    return int(row["stamp_ns"]) / 1e9 if row.get("stamp_ns") else float(row["t_s"])


def natural(p):
    return [int(x) if x.isdigit() else x.casefold() for x in re.split(r"(\d+)", p.name)]


def rows(path):
    if path:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            yield from csv.DictReader(f)


def measured_z(row):
    if row.get("z_est_mm"):
        return float(row["z_est_mm"])
    if row.get("distance_m"):
        return 1000 * float(row["distance_m"])
    return None


def replay(s, args):
    files = sorted((f for f in args.folder.iterdir() if f.is_file() and
                    f.suffix.lower() in (".jpg", ".jpeg", ".png", ".bmp")), key=natural)
    if not files:
        raise ValueError("Folder has no images")
    timeline = {}
    for row in rows(args.timestamps):
        name = row["image"].replace("\\", "/").rsplit("/", 1)[-1]
        if name in timeline:
            raise ValueError("Duplicate image: " + name)
        timeline[name] = row
    samples = sorted(rows(args.imu), key=stamp)
    stamps = list(map(stamp, samples))
    start = time.monotonic()
    previous = -math.inf
    for i, path in enumerate(files):
        row = timeline[path.name] if args.timestamps else {}
        t = stamp(row) if row else (stamps[0] if stamps else 0) + i / args.fps
        if t <= previous:
            raise ValueError("Timestamps must increase in natural filename order")
        previous = t
        if not i:
            first = t
        if not args.fast:
            time.sleep(max(0, start + (t - first) - time.monotonic()))
        imu = None
        if stamps:
            k = bisect.bisect_left(stamps, t)
            nearest = min((max(0, k - 1), min(len(stamps) - 1, k)), key=lambda j: abs(stamps[j] - t))
            if abs(stamps[nearest] - t) <= .050001:
                imu = [samples[nearest][axis] for axis in AXES]
        send_frame(s, path.read_bytes(), t, imu, measured_z(row))
    return len(files)


class LiveSensors:
    """Read the last complete record of an append-only CSV, including fast IMU logs."""
    def __init__(self, path):
        self.path = path
        with path.open("rb") as f:
            self.header = next(csv.reader([f.readline().decode("utf-8-sig")]))
        if "stamp_ns" not in self.header:
            raise ValueError("Live sensor log needs stamp_ns (Unix nanoseconds)")
        self.has_imu = all(axis in self.header for axis in AXES)
        if not self.has_imu and not {"z_est_mm", "distance_m"}.intersection(self.header):
            raise ValueError("Expected six IMU channels or a position column")

    def at(self, when_ns):
        with self.path.open("rb") as f:
            f.seek(max(0, f.seek(0, 2) - 8192))
            lines = f.read().split(b"\n")[:-1]
        for raw in reversed(lines[1:]):
            if not raw.strip():
                continue
            fields = next(csv.reader([raw.decode("utf-8")]))
            if len(fields) != len(self.header):
                continue
            row = dict(zip(self.header, fields))
            age = when_ns - int(row["stamp_ns"])
            if age < 0:
                continue
            if age > 50000000:
                break
            imu = [row[axis] for axis in AXES] if self.has_imu else None
            return imu, measured_z(row)
        return None, None


def camera(s, args):
    import cv2
    sensors = LiveSensors(args.sensor_log) if args.sensor_log else None
    cap = cv2.VideoCapture(args.camera)
    try:
        if not cap.isOpened():
            raise RuntimeError("Cannot open camera")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
        cap.set(cv2.CAP_PROP_FPS, args.fps)
        start = time.monotonic()
        count = 0
        while not args.limit or count < args.limit:
            ok, image = cap.read()
            t_s = time.monotonic() - start
            imu, z = sensors.at(time.time_ns()) if sensors else (None, None)
            if not ok:
                raise RuntimeError("Camera read failed")
            if not count:
                print("Actual input:", image.shape[1], "x", image.shape[0], flush=True)
            ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])
            if not ok:
                raise RuntimeError("JPEG encoding failed")
            send_frame(s, encoded.tobytes(), t_s, imu, z)
            count += 1
        return count
    finally:
        cap.release()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("host", help="Computer running 3D scaner in TCP mode")
    p.add_argument("--port", type=int, default=48210)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--folder", type=Path)
    source.add_argument("--camera", type=int, help="OpenCV device index")
    p.add_argument("--sensor-log", type=Path, help="Live camera: append-only sensor CSV with Unix stamp_ns")
    p.add_argument("--timestamps", type=Path)
    p.add_argument("--imu", type=Path)
    p.add_argument("--fps", type=float, default=5)
    p.add_argument("--fast", action="store_true", help="Replay without wall-clock delay")
    p.add_argument("--width", type=int, default=1280)
    p.add_argument("--height", type=int, default=720)
    p.add_argument("--limit", type=int, default=0, help="Stop after N camera frames")
    args = p.parse_args()
    if not 0 < args.fps <= 1000 or not 0 < args.port <= 65535 or args.limit < 0:
        p.error("Invalid fps, port or limit")
    if args.folder and args.sensor_log:
        p.error("--sensor-log is for --camera only")
    if args.camera is not None and (args.timestamps or args.imu or args.fast):
        p.error("CSV inputs and --fast are only for folder replay. For live sensors use send_frame().")
    with socket.create_connection((args.host, args.port), timeout=15) as s:
        try:
            count = replay(s, args) if args.folder else camera(s, args)
            print("Sent", count, "frames")
        except KeyboardInterrupt:
            print("Stopped")


if __name__ == "__main__":
    main()
