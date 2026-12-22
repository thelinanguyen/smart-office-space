"""Check sensor capture and replay using synthetic MQTT messages.

These offline tests compile the C detector and check how the analysis
handles duplicate readings, gaps and changes in motion or distance.
Run from the repository root with python3 -m unittest discover -s experiments -p 'sensor_test_*.py'.
"""

import csv
import json
from analyze_results import aggregate
from pathlib import Path
import tempfile
import unittest

from sensor_trial import compile_detector, samples, replay, summarize


def packet(i, *, boot="0123456789abcdef", pir=0, rise=0, mm=450):
    return json.dumps(dict(device_id="pod-01", boot_id=boot, sequence=i+1,
                           uptime_ms=60000+i*200, occupancy="POSSIBLY_VACANT",
                           sensor_health="OK", quiet_ms=0, pir=pir, pir_rise=rise,
                           distance_mm=mm, ultrasonic_error=0))


class TestTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.binary = Path(tmp.name) / "detector"
        compile_detector(cls.binary)

    def test_unconfirmed_and_incomplete_trials_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i, (truth, ok) in enumerate([("UNLABELLED", True), ("OCCUPIED", False),
                                              ("OCCUPIED", True)]):
                item = dict(condition="still", ground_truth=truth, capture_ok=ok,
                            live="UNKNOWN", combined="UNKNOWN", pir_only="OCCUPIED",
                            ultrasonic_only="UNKNOWN")
                with (Path(tmp) / f"{i}.csv").open("w") as stream:
                    writer = csv.DictWriter(stream, fieldnames=item)
                    writer.writeheader()
                    writer.writerow(item)
            groups = aggregate(Path(tmp).glob("*.csv"))
            self.assertEqual(groups["still", "combined"], [(0, 0, 1)])

    def test_duplicates_and_restarts(self):
        duplicate = json.loads(packet(0))
        duplicate["sequence"] = 2
        rows = samples([packet(0), packet(0), json.dumps(duplicate), packet(2)])
        self.assertEqual(len(rows), 2)
        with self.assertRaises(ValueError):
            samples([packet(0), packet(1, boot="2222222222222222")])
        with self.assertRaises(ValueError):
            samples([packet(1), packet(0)])

    def test_no_motion_is_inconclusive(self):
        rows = samples(packet(i) for i in range(300))
        replay(rows, self.binary)
        for key in ("pir_only", "combined", "ultrasonic_only", "live"):
            self.assertEqual({row[key] for row in rows}, {"UNKNOWN"})
        self.assertTrue(summarize(rows, "OCCUPIED"))
        self.assertFalse(summarize(rows[:120] + rows[145:], "OCCUPIED"))

    def test_pir_edge_does_not_confirm_combined_alone(self):
        rows = samples(packet(i, rise=int(i == 25)) for i in range(50))
        replay(rows, self.binary)
        self.assertEqual(rows[-1]["pir_only"], "OCCUPIED")
        self.assertEqual(rows[-1]["combined"], "UNKNOWN")

    def test_range_change_without_pir(self):
        rows = samples(packet(i, mm=450 if i < 30 else 350) for i in range(60))
        replay(rows, self.binary)
        self.assertEqual(rows[-1]["pir_only"], "UNKNOWN")
        self.assertEqual(rows[-1]["ultrasonic_only"], "OCCUPIED")
        self.assertEqual(rows[-1]["combined"], "OCCUPIED")

    def test_fusion_uses_retrigger(self):
        rows = samples(packet(i, rise=int(i == 35), mm=450 if i < 35 else 436)
                       for i in range(50))
        replay(rows, self.binary)
        self.assertEqual(rows[-1]["ultrasonic_only"], "UNKNOWN")
        self.assertEqual(rows[-1]["combined"], "OCCUPIED")


if __name__ == "__main__":
    unittest.main()
