from validators.imminent_risk import add_step, check

FULL = {"acting_role": "A", "backup_role": "B", "after_hours_cover": "C",
        "emergency_number": "112", "crisis_line": "14416", "verified_by": "D"}


def chapters():
    return [{"id": "escalation", "steps": []}]


def test_pass_when_configured():
    assert check(add_step(chapters(), FULL), FULL)["status"] == "PASS"


def test_fail_when_unverified_or_absent():
    cfg = {**FULL, "verified_by": ""}
    assert check(add_step(chapters(), cfg), cfg)["status"] == "FAIL"
    assert check(chapters(), FULL)["status"] == "FAIL"
