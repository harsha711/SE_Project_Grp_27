from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from resource_sampler import Resources


class ResourceTests(unittest.TestCase):
    def test_cpu_deltas_rss_and_pid_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pid = root / "123"
            pid.mkdir()
            (root / "meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 500 kB\n")

            def process(ticks, start):
                fields = ["0"] * 22
                fields[0] = "S"
                fields[11] = str(ticks)
                fields[19] = str(start)
                fields[21] = "2"
                (pid / "stat").write_text("123 (k6) " + " ".join(fields))

            (root / "stat").write_text("cpu 10 0 10 80 0 0 0 0\n")
            process(10, 100)
            clock = iter([1, 2, 3])
            sampler = Resources(root, lambda: next(clock))
            sampler.hz = 100
            sampler.page = 4096
            first = sampler.sample()
            self.assertIsNone(first["generator_cpu_cores"])
            self.assertEqual(first["generator_rss_bytes"], 8192)
            (root / "stat").write_text("cpu 20 0 20 160 0 0 0 0\n")
            process(30, 100)
            with patch("resource_sampler.os.cpu_count", return_value=4):
                second = sampler.sample()
            self.assertAlmostEqual(second["generator_cpu_cores"], 0.2)
            self.assertAlmostEqual(second["node_busy_cores"], 0.8)
            process(5, 200)
            self.assertAlmostEqual(sampler.sample()["generator_cpu_cores"], 0.05)


if __name__ == "__main__":
    unittest.main()
