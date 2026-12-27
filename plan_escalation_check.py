#!/usr/bin/env python3
"""Check a failing step in an inspectable agent plan can reach a human.

Approval gates decide whether a plan may start. Escalation decides what
happens when it goes wrong mid-run: who is told, how, how fast they must
acknowledge, who is next if they do not, and whether execution halts
instead of carrying on past a failure. This dependency-free checker
reads a plan JSON and verifies, before anything runs:

- every high-risk or irreversible step has an escalation owner and a
  reachable channel (its own, or the plan default);
- the owner is not the step's own actor (no escalating to yourself),
  and is not a placeholder like "tbd";
- acknowledgement has a positive timeout within a sane bound, so a
  failure cannot wait forever for a human who never saw it;
- a fallback owner, different from the primary, exists for risky steps;
- irreversible steps halt on failure instead of continuing;
- medium-risk steps at least warn when they have no escalation path.

Verdicts: ESCALATABLE (exit 0), REVIEW - warnings only (exit 1),
STRANDED - blockers found (exit 2), usage/IO error (exit 3).
"""
import argparse
import json
import sys

CHANNELS = {"email", "slack", "whatsapp", "sms", "phone", "pager",
            "webhook", "ticket", "teams", "discord"}
PLACEHOLDERS = {"", "tbd", "todo", "none", "n/a", "unknown", "-"}
SEVERITIES = {"low", "medium", "high", "critical"}


def _clean(value):
    return str(value).strip().lower() if value is not None else ""


def check_plan(plan, max_ack_minutes=30):
    """Return (verdict, findings) where findings are dicts."""
    findings = []

    def add(level, step_id, message):
        findings.append({"level": level, "step": step_id, "message": message})

    if not isinstance(plan, dict):
        return "STRANDED", [{"level": "blocker", "step": None,
                             "message": "plan is not a JSON object"}]
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        return "STRANDED", [{"level": "blocker", "step": None,
                             "message": "plan has no steps"}]

    defaults = plan.get("escalation") or {}
    if not isinstance(defaults, dict):
        defaults = {}
        add("warning", None, "plan-level escalation is not an object; ignored")
    default_owner = defaults.get("default_owner") or defaults.get("owner")
    default_channel = defaults.get("default_channel") or defaults.get("channel")

    seen_ids = set()
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            add("blocker", None, f"step {index} is not an object")
            continue
        step_id = step.get("id")
        if not step_id:
            add("blocker", None, f"step {index} has no id")
            step_id = f"#{index}"
        elif step_id in seen_ids:
            add("blocker", step_id, "duplicate step id")
        seen_ids.add(step_id)

        risk = _clean(step.get("risk") or "low")
        if risk not in {"low", "medium", "high"}:
            add("warning", step_id, f"unknown risk {risk!r}; treated as medium")
            risk = "medium"
        irreversible = bool(step.get("irreversible"))
        risky = risk == "high" or irreversible
        actor = _clean(step.get("actor"))

        esc = step.get("escalation")
        if esc is not None and not isinstance(esc, dict):
            add("blocker" if risky else "warning", step_id,
                "escalation is not an object")
            esc = None
        esc = esc or {}

        owner = esc.get("owner") or default_owner
        channel = esc.get("channel") or default_channel
        fallback = esc.get("fallback_owner")
        ack = esc.get("ack_timeout_minutes")

        if risky:
            if _clean(owner) in PLACEHOLDERS:
                add("blocker", step_id,
                    "risky/irreversible step has no escalation owner")
            if _clean(channel) in PLACEHOLDERS:
                add("blocker", step_id,
                    "risky/irreversible step has no escalation channel")
            if _clean(fallback) in PLACEHOLDERS:
                add("blocker", step_id,
                    "risky/irreversible step has no fallback owner")
            if irreversible and esc.get("halt_on_failure") is not True:
                add("blocker", step_id,
                    "irreversible step does not halt on failure")
        elif risk == "medium":
            if _clean(owner) in PLACEHOLDERS or _clean(channel) in PLACEHOLDERS:
                add("warning", step_id,
                    "medium-risk step has no escalation owner/channel")

        # Checks that apply whenever a value is present.
        if owner and _clean(owner) in PLACEHOLDERS - {""}:
            add("blocker" if risky else "warning", step_id,
                f"escalation owner is a placeholder ({owner!r})")
        if channel and _clean(channel) not in CHANNELS:
            add("blocker" if risky else "warning", step_id,
                f"unknown escalation channel {channel!r}")
        if owner and actor and _clean(owner) == actor:
            add("blocker" if risky else "warning", step_id,
                "escalation owner is the step's own actor (self-escalation)")
        if fallback and owner and _clean(fallback) == _clean(owner):
            add("blocker" if risky else "warning", step_id,
                "fallback owner is the same as the primary owner")

        if ack is None:
            if risky:
                add("blocker", step_id,
                    "risky/irreversible step has no ack_timeout_minutes")
        elif isinstance(ack, bool) or not isinstance(ack, (int, float)):
            add("blocker", step_id, "ack_timeout_minutes is not a number")
        elif ack <= 0:
            add("blocker", step_id, "ack_timeout_minutes must be positive")
        elif ack > max_ack_minutes:
            add("blocker" if risky else "warning", step_id,
                f"ack timeout {ack} min exceeds bound {max_ack_minutes} min")

        severity = _clean(esc.get("severity"))
        if severity:
            if severity not in SEVERITIES:
                add("warning", step_id, f"unknown escalation severity {severity!r}")
            elif risky and severity == "low":
                add("warning", step_id,
                    "risky step escalates at low severity; likely to be ignored")

    if any(f["level"] == "blocker" for f in findings):
        verdict = "STRANDED"
    elif findings:
        verdict = "REVIEW"
    else:
        verdict = "ESCALATABLE"
    return verdict, findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("plan", help="path to plan JSON")
    parser.add_argument("--max-ack-minutes", type=float, default=30,
                        help="longest allowed acknowledgement timeout (default 30)")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args(argv)
    try:
        with open(args.plan, encoding="utf-8") as fh:
            plan = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: cannot read plan: {exc}", file=sys.stderr)
        return 3
    verdict, findings = check_plan(plan, max_ack_minutes=args.max_ack_minutes)
    if args.json:
        print(json.dumps({"verdict": verdict, "findings": findings}, indent=2))
    else:
        print(f"Verdict: {verdict}")
        for f in findings:
            where = f" [{f['step']}]" if f["step"] else ""
            print(f"- {f['level'].upper()}{where} {f['message']}")
        if not findings:
            print("- no findings: every risky step can reach a human")
    return {"ESCALATABLE": 0, "REVIEW": 1, "STRANDED": 2}[verdict]


if __name__ == "__main__":
    raise SystemExit(main())
