import copy
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from plan_escalation_check import check_plan, main

EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "examples")

GOOD_STEP = {
    "id": "publish", "risk": "high", "irreversible": True, "actor": "agent",
    "escalation": {"owner": "lead", "channel": "pager",
                   "ack_timeout_minutes": 10, "fallback_owner": "oncall",
                   "halt_on_failure": True, "severity": "critical"},
}


def plan_with(step):
    return {"plan_id": "p1", "steps": [copy.deepcopy(step)]}


def messages(findings):
    return " | ".join(f["message"] for f in findings)


class EscalationCheckTests(unittest.TestCase):
    def test_good_step_is_escalatable(self):
        verdict, findings = check_plan(plan_with(GOOD_STEP))
        self.assertEqual(verdict, "ESCALATABLE")
        self.assertEqual(findings, [])

    def test_examples(self):
        with open(os.path.join(EXAMPLES, "escalatable-plan.json")) as fh:
            self.assertEqual(check_plan(json.load(fh))[0], "ESCALATABLE")
        with open(os.path.join(EXAMPLES, "stranded-plan.json")) as fh:
            self.assertEqual(check_plan(json.load(fh))[0], "STRANDED")

    def test_risky_step_without_escalation_is_stranded(self):
        verdict, findings = check_plan(plan_with(
            {"id": "pay", "risk": "high", "actor": "agent"}))
        self.assertEqual(verdict, "STRANDED")
        self.assertIn("no escalation owner", messages(findings))

    def test_plan_defaults_satisfy_owner_and_channel(self):
        step = copy.deepcopy(GOOD_STEP)
        del step["escalation"]["owner"], step["escalation"]["channel"]
        plan = plan_with(step)
        plan["escalation"] = {"default_owner": "lead", "default_channel": "slack"}
        self.assertEqual(check_plan(plan)[0], "ESCALATABLE")

    def test_self_escalation_blocked(self):
        step = copy.deepcopy(GOOD_STEP)
        step["escalation"]["owner"] = "agent"
        verdict, findings = check_plan(plan_with(step))
        self.assertEqual(verdict, "STRANDED")
        self.assertIn("self-escalation", messages(findings))

    def test_placeholder_owner_blocked(self):
        step = copy.deepcopy(GOOD_STEP)
        step["escalation"]["owner"] = "TBD"
        self.assertEqual(check_plan(plan_with(step))[0], "STRANDED")

    def test_unknown_channel_blocked_for_risky(self):
        step = copy.deepcopy(GOOD_STEP)
        step["escalation"]["channel"] = "carrier-pigeon"
        verdict, findings = check_plan(plan_with(step))
        self.assertEqual(verdict, "STRANDED")
        self.assertIn("unknown escalation channel", messages(findings))

    def test_missing_fallback_blocked(self):
        step = copy.deepcopy(GOOD_STEP)
        del step["escalation"]["fallback_owner"]
        self.assertIn("no fallback owner", messages(check_plan(plan_with(step))[1]))

    def test_same_fallback_blocked(self):
        step = copy.deepcopy(GOOD_STEP)
        step["escalation"]["fallback_owner"] = "lead"
        self.assertIn("same as the primary", messages(check_plan(plan_with(step))[1]))

    def test_irreversible_must_halt(self):
        step = copy.deepcopy(GOOD_STEP)
        step["escalation"]["halt_on_failure"] = False
        self.assertIn("does not halt", messages(check_plan(plan_with(step))[1]))

    def test_ack_timeout_rules(self):
        for bad in (None, 0, -5, "soon", True):
            step = copy.deepcopy(GOOD_STEP)
            if bad is None:
                del step["escalation"]["ack_timeout_minutes"]
            else:
                step["escalation"]["ack_timeout_minutes"] = bad
            self.assertEqual(check_plan(plan_with(step))[0], "STRANDED", bad)
        step = copy.deepcopy(GOOD_STEP)
        step["escalation"]["ack_timeout_minutes"] = 240
        self.assertEqual(check_plan(plan_with(step))[0], "STRANDED")
        self.assertEqual(
            check_plan(plan_with(step), max_ack_minutes=300)[0], "ESCALATABLE")

    def test_medium_without_escalation_only_warns(self):
        verdict, findings = check_plan(plan_with(
            {"id": "notify", "risk": "medium", "actor": "agent"}))
        self.assertEqual(verdict, "REVIEW")
        self.assertTrue(all(f["level"] == "warning" for f in findings))

    def test_low_severity_on_risky_step_warns(self):
        step = copy.deepcopy(GOOD_STEP)
        step["escalation"]["severity"] = "low"
        self.assertEqual(check_plan(plan_with(step))[0], "REVIEW")

    def test_duplicate_and_missing_ids_and_empty_plan(self):
        plan = {"steps": [copy.deepcopy(GOOD_STEP), copy.deepcopy(GOOD_STEP)]}
        self.assertIn("duplicate step id", messages(check_plan(plan)[1]))
        self.assertEqual(check_plan({"steps": []})[0], "STRANDED")
        self.assertEqual(check_plan({"steps": [{"risk": "low"}]})[0], "STRANDED")

    def test_cli_exit_codes(self):
        self.assertEqual(main([os.path.join(EXAMPLES, "escalatable-plan.json")]), 0)
        self.assertEqual(main([os.path.join(EXAMPLES, "stranded-plan.json")]), 2)
        self.assertEqual(main(["/nonexistent/plan.json"]), 3)


if __name__ == "__main__":
    unittest.main()
