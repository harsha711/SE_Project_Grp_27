"""Verify the operator's cluster pin survives Ansible's handoff to both guards."""
from pathlib import Path
import unittest

from jinja2 import Environment, StrictUndefined
import yaml

SITE = Path(__file__).resolve().parents[1] / "site.yml"


class ExperimentIdentityTests(unittest.TestCase):
    def setUp(self):
        self.play = yaml.safe_load(SITE.read_text())[0]
        self.preflight = next(task for task in self.play["pre_tasks"]
                              if task["name"].startswith("Refuse unsafe experiment targets"))
        self.deploy = next(task for task in self.play["tasks"][0]["block"]
                           if task["name"] == "Deploy staging without logging the optional Groq key")
        self.render = Environment(undefined=StrictUndefined).from_string

    def test_operator_pin_is_not_replaced_with_the_observed_target(self):
        supplied = "12345678-1234-1234-1234-123456789abc"
        observed = "87654321-4321-4321-4321-cba987654321"
        for task in [self.preflight, self.deploy]:
            value = self.render(task["environment"]["EXPECTED_CLUSTER_UID"]).render(
                expected_cluster_uid=supplied, experiment_cluster={"stdout": observed})
            self.assertEqual(value, supplied)
            self.assertNotEqual(value, observed)

    def test_blank_bootstrap_records_ownership_and_keeps_refusals_visible(self):
        value = self.render(self.deploy["environment"]["EXPECTED_CLUSTER_UID"]).render(
            expected_cluster_uid="", experiment_cluster={"stdout": "fresh-cluster"})
        self.assertEqual(value, "fresh-cluster")
        self.assertFalse(self.preflight.get("no_log", False))
        self.assertTrue(self.deploy["no_log"])


if __name__ == "__main__":
    unittest.main()
