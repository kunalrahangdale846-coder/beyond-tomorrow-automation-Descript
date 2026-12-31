from __future__ import annotations

import unittest

from scripts.validate_workflow_safety import validate


class WorkflowSafetyTests(unittest.TestCase):
    def test_repository_enforces_manual_production_and_credit_safety(self) -> None:
        self.assertEqual(validate(), [])


if __name__ == "__main__":
    unittest.main()
