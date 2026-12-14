import io
import unittest
import tempfile
from pathlib import Path
from tools.send_scan import send_frame, LiveSensors, natural


class Sink(io.BytesIO):
    def sendall(self, data):
        self.write(data)


class SenderTests(unittest.TestCase):
    def test_frame_formats(self):
        for imu, z, n in [(None, None, 2), (None, 5, 3), (range(6), None, 8), (range(6), 6, 9)]:
            stream = Sink()
            send_frame(stream, b"test\nabc", .25, imu, z)
            header, data = stream.getvalue().split(b"\n", 1)
            self.assertEqual(len(header.split(b",")), n)
            self.assertEqual(data, b"test\nabc")
            self.assertEqual(header.split(b",")[:2], [b"8", b"0.25"])

    def test_live_sensor_time_and_partial_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "s.csv"
            log.write_bytes(b"stamp_ns,ax,ay,az,gx,gy,gz,distance_m\n100000000,1,2,3,4,5,6,0.123\n130000000,1,")
            sensor = LiveSensors(log)
            self.assertEqual(sensor.at(136000000), (list("123456"), 123.0))
            self.assertEqual(sensor.at(175000000), (None, None))
            self.assertEqual(sensor.at(99999999), (None, None))

    def test_invalid_and_sort(self):
        with self.assertRaises(ValueError):
            send_frame(Sink(), b"jpg", float("nan"))
        self.assertLess(natural(Path("f9.jpg")), natural(Path("f10.jpg")))
