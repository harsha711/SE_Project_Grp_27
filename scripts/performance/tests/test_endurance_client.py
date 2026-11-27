import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "endurance_client", Path(__file__).resolve().parents[1] / "endurance-client.py"
)
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)


class ClientTests(unittest.TestCase):
    def exercise(self, body):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker = root / "worker.py"
            worker.write_text("import sys\nsys.stdin.readline()\n" + body)
            output = root / "output"
            with patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}):
                result = client.run([sys.executable, str(worker)])
            return result, output.read_text() if output.exists() else ""

    def test_healthy_receipt_is_written_only_for_the_invocation(self):
        result, output = self.exercise(
            "print('/var/lib/howl2go-performance/public/20261123T000000Z-123')\n"
        )
        self.assertEqual(result, 0)
        self.assertEqual(
            output,
            "artifact_path=/var/lib/howl2go-performance/public/20261123T000000Z-123\n",
        )

    def test_refusal_without_receipt_publishes_nothing(self):
        result, output = self.exercise("sys.exit(1)\n")
        self.assertEqual(result, 1)
        self.assertEqual(output, "")
