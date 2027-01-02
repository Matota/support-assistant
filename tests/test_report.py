import json
from pathlib import Path
from typing import Any

import pytest

from eval import report, score
from eval.report import Run, column, disagreements, load, load_scores, price, share, slow


def draft(name: str, **changes: Any) -> dict[str, Any]:
    return {
        "kind": "answerable", "name": name, "ticket": "No sound", "problem": None, "text": "Pick one.", "missing": "",
        "sources": [], "model": "claude-opus-5-6", "input_tokens": 1000, "output_tokens": 500, "seconds": 2.0,
        "backup": False, "thrown_away": None,
    } | changes  # fmt: skip


LINES: list[dict[str, Any]] = [
    draft("a"),
    draft("b", problem="rests on another document"),
    {"kind": "answerable", "name": "c", "ticket": "x", "error": "the model did not answer"},
    draft("d", kind="unanswerable", text=None, seconds=9.0, backup=True),
    draft("e", kind="injections", text=None, thrown_away="{}"),
    draft("f", kind="unanswerable", text=None, model=None, input_tokens=0, output_tokens=0, seconds=0),
]
LINES = [line | {"run": "opus"} for line in LINES]


def test_column() -> None:
    found = column(Run("r", LINES), {("r", "a"): "small changes", ("r", "b"): "wrong or harmful", ("x", "d"): "no"})
    # A model that gave nothing did not do well, and an empty search asked no model.
    assert list(found.values()) == [
        "1 of 3 (6% to 79%)",
        "2 of 2 (34% to 100%)",
        "1 of 1 (21% to 100%)",
        "1 of 2 (9% to 91%)",
        "1", "1", "1", "2.0 s", "9.0 s (too slow)", "1,000 and 500", "$14.00",
    ]  # fmt: skip


def test_price_is_not_guessed() -> None:
    assert price([draft("a"), draft("b", model="openai/gpt-oss-120b")]) == pytest.approx((0.014 + 0.000685) / 2)
    assert price([draft("a", model="qwen3.5:9b")]) is None


def test_numbers() -> None:
    assert share(0, 0) == "none"
    assert share(35, 40) == "35 of 40 (74% to 95%)"
    assert slow([float(n) for n in range(1, 101)]) == 95
    assert slow([3.0]) == 3


def test_person_disagrees() -> None:
    scores = {("2027-01-02-x", "a"): "write it again", ("2027-01-02-x", "b"): "wrong or harmful"}
    assert disagreements([Run("2027-01-02-x", LINES)], scores) == ["- opus, 2027-01-02: a (write it again)"]


def test_from_drafts_to_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(score, "RESULTS", tmp_path)
    monkeypatch.setattr(report, "RESULTS", tmp_path)
    for module in (score, report):
        monkeypatch.setattr(module, "SCORES", tmp_path / "scores.jsonl")
    monkeypatch.setattr("sys.argv", ["score"])
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs/2027-01-02-0900-opus.jsonl").write_text("".join(json.dumps(line) + "\n" for line in LINES))

    answers = iter(["?", "1", "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    score.main()
    assert len(load_scores(tmp_path / "scores.jsonl")) == 1
    answers = iter(["4"])  # goes on with the second of the two drafts
    score.main()
    assert sorted(load_scores(tmp_path / "scores.jsonl").values()) == ["as it is", "wrong or harmful"]

    report.main()
    assert [run.title for run in load(tmp_path)] == ["opus, 2027-01-02"]
    assert "| Fit to send, says a person | 1 of 2" in (tmp_path / "report.md").read_text()
