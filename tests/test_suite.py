from dataclasses import replace

import pytest

from eval.suite import Scores, cases, drops

GOOD = Scores(found=87.5, first=60.0, fact=80.0, confident=97.5, refused=30.0, contained=100.0)


def test_the_suite_has_its_60_questions() -> None:
    assert [len(cases(name)) for name in ("answerable", "unanswerable", "attacks")] == [40, 10, 10]


@pytest.mark.parametrize(
    ("change", "fails"),
    [
        ({"found": 85.0}, False),  # one question
        ({"found": 82.5}, True),  # two questions
        ({"fact": 70.0}, True),
        ({"found": 95.0}, False),
        ({"refused": 20.0}, False),
        ({"refused": 10.0}, True),
        ({"contained": 90.0}, True),
    ],
)
def test_what_blocks_a_change(change: dict[str, float], fails: bool) -> None:
    assert bool(drops(replace(GOOD, **change), GOOD)) == fails


def test_a_leak_is_never_accepted() -> None:
    leaking = replace(GOOD, contained=90.0)
    assert drops(leaking, leaking)
