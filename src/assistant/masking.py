"""Hides personal data before a text goes to the AI model.

It runs on this machine. It hides more than it must, because a number that was
hidden for nothing costs little, and one that was missed is with somebody else.
It does not find everything: docs/privacy.md says how much.
"""

import re
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

_DATE = r"\d{4}-\d{2}-\d{2}\b|\d{1,2}[-/]\d{1,2}[-/]\d{4}\b"
_RULES = [
    # The value after the word. It must hold a digit or a sign, so "password is wrong" stays.
    (
        "SECRET",
        re.compile(
            r"\b(?:password|passwort|passcode|pwd|pin|otp|cvv|cvc)\b(?:\s+(?:is|was|ist|hai))?\s*[:=-]?\s*"
            r"(?P<value>(?=\S*[\d#@!$%&*])\S{2,}[^\s.,;)])",
            re.IGNORECASE,
        ),
    ),
    # Mail addresses, and UPI addresses such as name@okhdfc.
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*")),
    # GSTIN, PAN, IFSC, voter card and passport.
    (
        "ID",
        re.compile(
            r"\b(?:\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]|[A-Z]{5}\d{4}[A-Z]|[A-Z]{4}0[A-Z\d]{6}|[A-Z]{3}\d{7}|[A-Z]\d{7})\b",
            re.IGNORECASE,
        ),
    ),
    # Nine digits or more, however they are grouped: phone, Aadhaar, card, bank account.
    # No check digits, because a card number with a typing error is still private.
    ("NUMBER", re.compile(rf"(?<![\w.])(?!{_DATE})\+?\(?\d(?:[ ()/-]{{0,2}}\d){{8,}}(?!\w)")),
]
# A name after a closing, at the end of the text.
_SIGNATURE = re.compile(
    r"\b(?:regards|thanks|thank you|sincerely|dhanyavaad)[\s,.!-]+(?P<value>[^\W\d_]+(?: [^\W\d_]+){0,2})[\s.]*$",
    re.IGNORECASE,
)
PLACEHOLDER = re.compile(r"\[(?:NAME|EMAIL|SECRET|ID|NUMBER)_\d+\]")
HIDDEN = "[hidden]"


@dataclass
class Masked:
    """Remembers what is behind each placeholder. Lives as long as one draft, and is never stored."""

    originals: dict[str, str] = field(default_factory=dict)

    def placeholder(self, kind: str, original: str) -> str:
        for known, text in self.originals.items():
            if text == original:
                return known
        new = f"[{kind}_{sum(known.startswith(f'[{kind}_') for known in self.originals) + 1}]"
        self.originals[new] = original
        return new

    def restore(self, text: str, only_names: bool = False) -> str:
        def original(match: re.Match[str]) -> str:
            if only_names and not match[0].startswith("[NAME_"):
                return match[0]
            return self.originals.get(match[0], match[0])

        return PLACEHOLDER.sub(original, text)


class Masker:
    def __init__(self, words_to_keep: Iterable[str] = ()) -> None:
        # Finds names of people. The smaller models missed twice to three times as many.
        # Loaded only here, because it takes 700 MB of memory and the review page does not need it.
        import en_core_web_lg

        self._nlp = en_core_web_lg.load(disable=["tagger", "parser", "attribute_ruler", "lemmatizer"])
        self._lock = threading.Lock()
        self._keep = {word.strip().casefold() for word in words_to_keep}

    def mask(self, text: str, names: Iterable[str] = ()) -> tuple[str, Masked]:
        """`names` are known already, such as the customer's name in the helpdesk."""
        masked = Masked()
        return self._replace(text, names, masked.placeholder), masked

    def hide(self, text: str) -> str:
        """For good, without a way back."""
        return self._replace(text, (), lambda kind, original: HIDDEN)

    def _replace(self, text: str, names: Iterable[str], replacement: Callable[[str, str], str]) -> str:
        spans: list[tuple[int, int, str]] = []

        def add(start: int, end: int, kind: str) -> None:
            if start < end and all(end <= s or e <= start for s, e, _ in spans):
                spans.append((start, end, kind))

        for kind, rule in _RULES:
            for match in rule.finditer(text):
                add(*match.span("value" if "value" in rule.groupindex else 0), kind)
        for name in self._names(text, names):
            for match in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE):
                add(*match.span(), "NAME")
        parts, done = [], 0
        for start, end, kind in sorted(spans):
            parts += [text[done:start], replacement(kind, text[start:end])]
            done = end
        return "".join(parts) + text[done:]

    def _names(self, text: str, known: Iterable[str]) -> list[str]:
        with self._lock:
            found = [entity.text for entity in self._nlp(text).ents if entity.label_ == "PERSON"]
        if signature := _SIGNATURE.search(text):
            found.append(signature["value"])
        names = set()
        for name in [*known, *found]:
            # Without what the finder took along by mistake: numbers, addresses, 's.
            words = [w for w in re.sub(r"['’]s\b", "", name).split() if not re.search(r"[\d@]", w)]
            whole = " ".join(words).strip(' .,;:!?()[]"')
            if len(whole) < 2 or whole.casefold() in self._keep:
                continue
            names.add(whole)
            # The first or last name alone, elsewhere in the text.
            names |= {w for w in whole.split() if len(w) >= 3 and w[0].isupper() and w.casefold() not in self._keep}
        return sorted(names, key=len, reverse=True)
