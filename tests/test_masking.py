import pytest

from assistant.masking import Masker
from eval.personal_data import check


@pytest.mark.parametrize(("name", "at_least"), [("tuning", 24), ("unseen", 29)])
def test_finds_as_much_as_before(masker: Masker, name: str, at_least: int) -> None:
    hidden, _, missed, _ = check(masker, name)
    assert hidden >= at_least, missed


def test_known_name_is_hidden_everywhere(masker: Masker) -> None:
    before = "imran cannot log in. Ask Imran, or Imran Quadri."
    text, masked = masker.mask(before, ["Imran Quadri"])
    assert "mran" not in text
    assert masked.restore(text) == before


@pytest.mark.parametrize(
    "text",
    [
        "on 2026-12-14 at 10:30",
        "from 01/12/2026 to 31/12/2026",
        "error 0x80070005",
        "Rs 24,500",
        "server 192.168.1.20",
        "password is wrong",
    ],
)
def test_useful_details_stay(masker: Masker, text: str) -> None:
    assert masker.mask(text)[0] == text


def test_same_text_gets_same_placeholder(masker: Masker) -> None:
    text, masked = masker.mask("a@x.in, b@x.in and a@x.in")
    assert text == "[EMAIL_1], [EMAIL_2] and [EMAIL_1]"
    assert masked.restore(text) == "a@x.in, b@x.in and a@x.in"
