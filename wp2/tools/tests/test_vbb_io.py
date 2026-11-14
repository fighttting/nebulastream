import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vbb_io  # noqa: E402

CSV_HEADER = ("id:UINT64:NOT_NULLABLE,ts:UINT64:NOT_NULLABLE,update_ts:UINT64:NOT_NULLABLE,"
              "batch:UINT64:NOT_NULLABLE,state:UINT64:NOT_NULLABLE,lon:FLOAT64:NOT_NULLABLE,"
              "lat:FLOAT64:NOT_NULLABLE,delay_s:INT64:IS_NULLABLE\n")


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, text):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path


class ColumnNameTest(unittest.TestCase):
    def test_strips_type_and_nullability(self):
        self.assertEqual(vbb_io.column_name("delay_s:INT64:IS_NULLABLE"), "delay_s")

    def test_plain_name_is_kept_and_lowercased(self):
        self.assertEqual(vbb_io.column_name("ID"), "id")


class ParseValueTest(unittest.TestCase):
    def test_empty_delay_is_unknown(self):
        self.assertIsNone(vbb_io.parse_value("delay_s", ""))

    def test_negative_delay(self):
        self.assertEqual(vbb_io.parse_value("delay_s", "-60"), -60)

    def test_float_column(self):
        self.assertEqual(vbb_io.parse_value("lon", "13.4"), 13.4)

    def test_boolean(self):
        self.assertIs(vbb_io.parse_value("late", "true"), True)
        self.assertIs(vbb_io.parse_value("late", "false"), False)

    def test_integer_late_count(self):
        self.assertEqual(vbb_io.parse_value("late", "3"), 3)

    def test_text(self):
        self.assertEqual(vbb_io.parse_value("rect", "R1_center"), "R1_center")


class ReadStreamTest(TempDirTest):
    def test_csv_rows_in_file_order_with_unknown_delay(self):
        path = self.write("s.csv", CSV_HEADER
                          + "7,100,90,1,1,13.4,52.5,240\n"
                          + "7,100,90,1,1,13.4,52.5,240\n"  # duplicate must be kept
                          + "5,100,80,1,3,0.0,0.0,\n"
                          + "0,100,100,1,0,0.0,0.0,\n")
        rows = list(vbb_io.read_stream(path))
        self.assertEqual([r["id"] for r in rows], [7, 7, 5, 0])
        self.assertEqual(rows[0]["delay_s"], 240)
        self.assertIsNone(rows[2]["delay_s"])
        self.assertEqual(rows[0]["lon"], 13.4)

    def test_jsonl_uppercase_keys_and_null_delay(self):
        path = self.write("s.jsonl",
                          '{"ID": 7, "TS": 100, "UPDATE_TS": 90, "BATCH": 1, "STATE": 1, '
                          '"LON": 13.4, "LAT": 52.5, "DELAY_S": null}\n\n')
        rows = list(vbb_io.read_stream(path))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], 7)
        self.assertIsNone(rows[0]["delay_s"])

    def test_csv_and_jsonl_give_same_rows(self):
        csv_path = self.write("s.csv", CSV_HEADER + "7,100,90,1,1,13.4,52.5,\n")
        json_path = self.write("s.jsonl",
                               '{"ID": 7, "TS": 100, "UPDATE_TS": 90, "BATCH": 1, "STATE": 1, '
                               '"LON": 13.4, "LAT": 52.5, "DELAY_S": null}\n')
        self.assertEqual(list(vbb_io.read_stream(csv_path)), list(vbb_io.read_stream(json_path)))

    def test_missing_column_is_an_error(self):
        path = self.write("s.jsonl", '{"ID": 7}\n')
        with self.assertRaises(ValueError):
            list(vbb_io.read_stream(path))

    def test_unknown_extension_is_an_error(self):
        with self.assertRaises(ValueError):
            list(vbb_io.read_stream(self.write("s.txt", "")))


class RectanglesAndWriteTest(TempDirTest):
    def test_read_rectangles(self):
        path = self.write("r.csv",
                          "rect:VARSIZED:NOT_NULLABLE,west:FLOAT64:NOT_NULLABLE,east:FLOAT64:NOT_NULLABLE,"
                          "south:FLOAT64:NOT_NULLABLE,north:FLOAT64:NOT_NULLABLE\n"
                          "R1_center,13.375,13.43,52.485,52.54\n")
        self.assertEqual(vbb_io.read_rectangles(path),
                         [{"rect": "R1_center", "west": 13.375, "east": 13.43,
                           "south": 52.485, "north": 52.54}])

    def test_write_then_read_round_trip(self):
        path = self.dir / "m.csv"
        vbb_io.write_typed_csv(path, vbb_io.MATCHES_HEADER, [[1, 100, "R1", 7, True]])
        self.assertEqual(path.read_bytes(),
                         (",".join(vbb_io.MATCHES_HEADER) + "\r\n1,100,R1,7,true\r\n").encode())
        self.assertEqual(list(vbb_io.read_typed_csv(path)),
                         [{"batch": 1, "ts": 100, "rect": "R1", "id": 7, "late": True}])


if __name__ == "__main__":
    unittest.main()
