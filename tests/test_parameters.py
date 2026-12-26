"""Validate declared readings independently of telemetry and effect estimation."""

import json
import unittest

from src.tuning.parameters import catalog, validate_change


class ParameterCatalogTest(unittest.TestCase):
    def test_unique_bilingual_json_records_and_drivetrain_filter(self):
        all_sliders = catalog()
        self.assertEqual(json.loads(json.dumps(all_sliders, allow_nan=False)), all_sliders)
        keys = {row["key"] for row in all_sliders}
        self.assertEqual(len(keys), len(all_sliders))
        self.assertTrue({f"gear_{i}" for i in range(1, 11)} <= keys)
        self.assertTrue(all(r["name"] and r["name_zh"] and r["unit"] for r in all_sliders))
        for drive in ("FWD", "RWD", "AWD"):
            available = {r["key"] for r in catalog(drive)}
            self.assertEqual(available, {r["key"] for r in all_sliders if drive in r["drives"]})
            self.assertEqual("center_rear" in available, drive == "AWD")
            for mode in ("accel", "decel"):
                self.assertEqual(f"diff_{mode}_front" in available, drive != "RWD")
                self.assertEqual(f"diff_{mode}_rear" in available, drive != "FWD")
        with self.assertRaises(ValueError):
            catalog("unknown")

    def test_all_boundaries_and_units(self):
        for r in catalog():
            k, lo, hi, drive = r["key"], r["min"], r["max"], r["drives"][0]
            with self.subTest(k=k):
                self.assertEqual(validate_change(k, lo, hi, lo, drive), r)
                self.assertEqual(validate_change(k, hi, lo, hi, drive), r)
                for invalid in (lo - r["step"], hi + r["step"], lo + r["step"] / 2):
                    with self.assertRaises(ValueError):
                        validate_change(k, lo, invalid, lo, drive)
        for key, a, b, unit in (
            ("arb_front", 30.81, 29.81, "game"),
            ("diff_decel_rear", 25, 27, "%"),
            ("brake_pressure", 110, 120, "%"),
            ("gear_10", 0.79, 0.78, "ratio"),
            ("spring_rear", 531.1, 511.9, "lb/in"),
            ("height_rear", 3.5, 3.6, "in"),
            ("toe_front", -0.1, 0, "°"),
            ("camber_rear", -1.1, -1.2, "°"),
            ("pressure_front", 28.5, 29.0, "psi"),
            ("aero_rear", 130, 140, "lb"),
        ):
            with self.subTest(key=key):
                self.assertEqual(validate_change(key, a, b, a, "AWD")["unit"], unit)

    def test_bad_readings_are_never_silently_fixed(self):
        for value in (None, True, "55", float("nan"), float("inf"), -float("inf"), 42.2, 101):
            for index in range(3):
                readings = [50, 51, 50]
                readings[index] = value
                with self.subTest(index=index, value=value), self.assertRaises(ValueError):
                    validate_change("brake_front", *readings, "AWD")
        for k, a, b, restored, drive in (
            ("arb_front", 30, 30, 30, "FWD"),
            ("arb_front", 30, 29, 30.01, "FWD"),
            ("center_rear", 65, 63, 65, "RWD"),
            ("diff_accel_front", 25, 27, 25, "RWD"),
            ("diff_decel_rear", 25, 27, 25, "FWD"),
            ("height_front", 0, 1, 0, "RWD"),
            ("gear_11", 1, 2, 1, "RWD"),
            ("arb_rear", 30, 29, 30, None),
        ):
            with self.subTest(parameter=k, drive=drive), self.assertRaises(ValueError):
                validate_change(k, a, b, restored, drive)

    def test_return_values_do_not_change_the_schema(self):
        row = validate_change("center_rear", 65, 63, 65, "AWD")
        row["drives"].append("FWD")
        row["step"] = 0
        catalog()[0]["drives"].clear()
        self.assertEqual(validate_change("center_rear", 65, 63, 65, "AWD")["step"], 1)
        self.assertTrue(catalog()[0]["drives"])
        with self.assertRaises(ValueError):
            validate_change("center_rear", 65, 63, 65, "FWD")
