import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gen_rectangles  # noqa: E402
import vbb_io  # noqa: E402

BBOX = (13.0, 14.0, 52.0, 53.0)


class ParseTest(unittest.TestCase):
    def test_percent_and_plain_fraction(self):
        self.assertAlmostEqual(gen_rectangles.parse_fraction("0.1%"), 0.001)
        self.assertAlmostEqual(gen_rectangles.parse_fraction("50%"), 0.5)
        self.assertAlmostEqual(gen_rectangles.parse_fraction("0.01"), 0.01)

    def test_fraction_out_of_range(self):
        for bad in ["0", "0%", "-1%", "101%", "2"]:
            with self.subTest(text=bad), self.assertRaises(ValueError):
                gen_rectangles.parse_fraction(bad)

    def test_label(self):
        self.assertEqual(gen_rectangles.fraction_label(0.001), "a0.1pct")
        self.assertEqual(gen_rectangles.fraction_label(0.5), "a50pct")


class RectangleTest(unittest.TestCase):
    def area(self, r):
        west, east, south, north = r
        return (east - west) * (north - south)

    def test_area_is_the_fraction_of_the_bbox(self):
        for f in [0.001, 0.01, 0.1, 0.5, 1.0]:
            with self.subTest(fraction=f):
                self.assertAlmostEqual(self.area(gen_rectangles.make_rectangle(BBOX, f, (13.5, 52.5))),
                                       f * self.area(BBOX), places=5)

    def test_centered_and_same_aspect_ratio(self):
        bbox = (13.0, 14.0, 52.0, 52.5)
        west, east, south, north = gen_rectangles.make_rectangle(bbox, 0.04, (13.4, 52.3))
        self.assertAlmostEqual((west + east) / 2, 13.4)
        self.assertAlmostEqual((south + north) / 2, 52.3)
        self.assertAlmostEqual((east - west) / (north - south), 2.0)

    def test_full_fraction_at_bbox_centre_is_the_bbox(self):
        self.assertEqual(gen_rectangles.make_rectangle(BBOX, 1.0, (13.5, 52.5)), BBOX)

    def test_generate_names_every_fraction_and_centre(self):
        rows = gen_rectangles.generate(BBOX, [0.001, 0.1], [(13.5, 52.5), (13.2, 52.2)])
        self.assertEqual([r[0] for r in rows], ["a0.1pct_c0", "a0.1pct_c1", "a10pct_c0", "a10pct_c1"])


class MainTest(unittest.TestCase):
    def run_main(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            return gen_rectangles.main(list(args))

    def test_bbox_option_writes_rectangles_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "r.csv"
            self.run_main("--bbox", "13,14,52,53", "--fractions", "100%", "--output", str(out))
            self.assertEqual(out.read_bytes(),
                             (",".join(gen_rectangles.RECTANGLES_HEADER)
                              + "\r\na100pct_c0,13.0,14.0,52.0,53.0\r\n").encode())
            self.assertEqual(vbb_io.read_rectangles(out),
                             [{"rect": "a100pct_c0", "west": 13.0, "east": 14.0,
                               "south": 52.0, "north": 53.0}])

    def test_bbox_from_input_ignores_inactive_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "s.jsonl"
            rows = [{"ID": 1, "TS": 1, "UPDATE_TS": 1, "BATCH": 1, "STATE": 1,
                     "LON": 13.2, "LAT": 52.4, "DELAY_S": None},
                    {"ID": 2, "TS": 1, "UPDATE_TS": 1, "BATCH": 1, "STATE": 1,
                     "LON": 13.6, "LAT": 52.6, "DELAY_S": None},
                    {"ID": 3, "TS": 1, "UPDATE_TS": 1, "BATCH": 1, "STATE": 3,
                     "LON": 0.0, "LAT": 0.0, "DELAY_S": None}]
            src.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            out = Path(tmp) / "r.csv"
            self.run_main("--input", str(src), "--fractions", "100%", "--output", str(out))
            rect = vbb_io.read_rectangles(out)[0]
            self.assertEqual((rect["west"], rect["east"], rect["south"], rect["north"]),
                             (13.2, 13.6, 52.4, 52.6))

    def test_several_centres(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "r.csv"
            self.run_main("--bbox", "13,14,52,53", "--center", "13.2,52.2", "--center", "13.8,52.8",
                          "--output", str(out))
            self.assertEqual(len(vbb_io.read_rectangles(out)), 8)  # 4 default fractions x 2

    def test_bad_arguments(self):
        for args in [["--bbox", "14,13,52,53"], ["--bbox", "13,14,52"],
                     ["--bbox", "13,14,52,53", "--center", "13.5"],
                     ["--bbox", "13,14,52,53", "--fractions", "200%"]]:
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    self.run_main(*args, "--output", "unused.csv")


if __name__ == "__main__":
    unittest.main()
