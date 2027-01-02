from pathlib import Path
import tempfile
import unittest
from idle_v3 import sample, active_model, load_file, compose, DIGEST
from perform import REST, channels


class IdleTests(unittest.TestCase):
    def setUp(self):
        self.model = (
            {
                "EyeLOpen": ([0.0, 0.5, 1.0], [1.0, 0.351, 1.0]),
                "AngleY": ([0.0, 1.0], [7.0, -4.0]),
                "Breath": ([0.0, 1.0], [0.0, 1.0]),
            },
            1.0,
        )

    def test_linear(self):
        self.assertEqual(sample(self.model, 0.5)["EyeLOpen"], 0.351)
        self.assertEqual(sample(self.model, 0.5), sample(self.model, 120.5))
        self.assertAlmostEqual(sample(self.model, 0.25)["EyeLOpen"], 0.6755)

    def test_composition(self):
        self.assertDictEqual(
            compose(REST, self.model, 0.5, channels), dict(REST, **sample(self.model, 0.5))
        )
        pose = dict(REST, AngleY=30.0, Breath=0.3, MouthOpenY=0.2, EyeLOpen=0.15)
        new = compose(pose, self.model, 0.5, channels)
        self.assertEqual(new["EyeLOpen"], 0.15)
        self.assertEqual(new["MouthOpenY"], 0.2)
        self.assertEqual(new["AngleY"], 30.0)
        self.assertAlmostEqual(new["Breath"], 0.65)
        self.assertEqual(pose["Breath"], 0.3)

    def test_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "Blue-R15-HD.model3.json"
            p.write_text('{"FileReferences":{}}')
            self.assertIsNone(active_model(folder))
            with self.assertRaises(ValueError):
                active_model(folder, DIGEST)
            with self.assertRaises(ValueError):
                load_file(p)
