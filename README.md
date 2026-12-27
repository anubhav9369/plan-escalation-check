# plan-escalation-check

Check that a failing step in an inspectable agent plan can actually
reach a human.

Approval gates decide whether a plan may start. Escalation decides
what happens when it goes wrong mid-run: who is told, how, how fast
they must acknowledge, who is next if they do not, and whether
execution halts instead of carrying on past a failure. This small,
dependency-free checker reads a plan JSON and verifies, before
anything runs:

- every high-risk or irreversible step has an escalation **owner** and
  a reachable **channel** (its own, or the plan default);
- the owner is not the step's own **actor** (no escalating to
  yourself) and not a placeholder like `tbd`;
- acknowledgement has a positive `ack_timeout_minutes` within a bound
  (default 30, `--max-ack-minutes`), so a failure cannot wait forever
  for a human who never saw it;
- a **fallback owner**, different from the primary, exists for risky
  steps;
- irreversible steps **halt on failure** instead of continuing;
- medium-risk steps warn when they have no escalation path, and risky
  steps escalating at `low` severity warn too (likely to be ignored).

## Usage

```bash
python3 plan_escalation_check.py examples/escalatable-plan.json
python3 plan_escalation_check.py examples/stranded-plan.json --json
```

Verdicts: `ESCALATABLE` (exit 0), `REVIEW` — warnings only (exit 1),
`STRANDED` — blockers found (exit 2), usage/IO error (exit 3).

## Plan shape

```json
{
  "plan_id": "refund-batch-7",
  "escalation": {"default_owner": "ops-oncall", "default_channel": "slack"},
  "steps": [
    {
      "id": "issue-refunds",
      "risk": "high",
      "irreversible": true,
      "actor": "agent",
      "escalation": {
        "owner": "payments-lead",
        "channel": "pager",
        "ack_timeout_minutes": 10,
        "fallback_owner": "ops-oncall",
        "halt_on_failure": true,
        "severity": "critical"
      }
    }
  ]
}
```

Known channels: `email`, `slack`, `whatsapp`, `sms`, `phone`,
`pager`, `webhook`, `ticket`, `teams`, `discord`.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Part of a series of small checks for trustworthy, human-approved
agent plans: inspectable plans, approval gates, sandboxed and
observable execution, and now escalation when execution fails.
