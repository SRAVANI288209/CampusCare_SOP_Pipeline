from validators.publish_gate import check


def test_zero_score_is_never_publishable():
    report = {"passed": True, "avg_chapter_rubric_score": 0, "rubric_threshold": 95}
    assert not check(report, [], {})["publishable"]
