import json
from pathlib import Path

import pytest

from assistant.documents import BadDocument, Document, chunks, help_center, internal_notes, solved_tickets
from assistant.embedding import MAX_TOKENS, Embedder

SAMPLE = Path(__file__).parent.parent / "sample"


def article(tmp_path: Path, text: str, **shared: str) -> str:
    (tmp_path / "docs").mkdir()
    (tmp_path / "include").mkdir()
    (tmp_path / "docs" / "a.mdx").write_text(f"---\ntitle: A\n---\n\n{text}\n")
    for name, part in shared.items():
        (tmp_path / "include" / f"{name}.mdx").write_text(part)
    [document] = help_center(tmp_path)
    return document.text


# The second form, without a semicolon, is also in the real articles.
@pytest.mark.parametrize("end", [";", ""])
def test_shared_parts_are_put_in_place(tmp_path: Path, end: str) -> None:
    text = article(
        tmp_path, f'import Part from "../include/_Part.mdx"{end}\n\nBefore\n\n<Part />', _Part="From the shared part"
    )
    assert text == "Before\n\nFrom the shared part"


def test_layout_goes_and_words_stay(tmp_path: Path) -> None:
    text = article(
        tmp_path,
        'import {Tabs,\n  TabItem} from "x";\n\n<Tabs>\n<TabItem label="Mobile">\n'
        "Tap **Mute**, see [quiet hours](/help/quiet).\n</TabItem>\n</Tabs>\n\n"
        "`<time:now>` and [this](not a link)",
    )
    assert text == "**Mobile:**\nTap **Mute**, see quiet hours.\n\n`<time:now>` and [this](not a link)"


def test_sentence_that_starts_with_import_stays(tmp_path: Path) -> None:
    text = article(tmp_path, 'import tool works from a "dump";\nand more')
    assert text == 'import tool works from a "dump";\nand more'


@pytest.mark.parametrize("groups", ["", "groups: []", "groups: billing", "groups: [1]"])
def test_note_without_groups_is_refused(tmp_path: Path, groups: str) -> None:
    (tmp_path / "refunds.md").write_text(f"---\ntitle: Refunds\n{groups}\n---\nText")
    with pytest.raises(BadDocument, match=r"refunds\.md"):
        list(internal_notes(tmp_path))


def test_ticket_without_groups_is_refused(tmp_path: Path) -> None:
    ticket = {"id": 1, "subject": "s", "question": "q", "solution": "a"}
    (tmp_path / "tickets.jsonl").write_text(json.dumps(ticket))
    with pytest.raises(BadDocument, match="line 1"):
        list(solved_tickets(tmp_path))


def test_all_sample_documents_fit_the_model(embedder: Embedder) -> None:
    documents = [
        *help_center(SAMPLE / "help-center"),
        *internal_notes(SAMPLE / "internal" / "notes"),
        *solved_tickets(SAMPLE / "internal" / "tickets"),
    ]
    assert len(documents) == 286
    for document in documents:
        for piece in chunks(document, embedder.count_tokens, MAX_TOKENS):
            assert embedder.count_tokens(f"{piece.heading}\n{piece.body}") <= MAX_TOKENS, document.path


def test_cutting_loses_no_words(embedder: Embedder) -> None:
    text = "# One\n\n" + " ".join(f"word{n}" for n in range(500)) + "\n\n```\n# not a heading\n```\n\n## Two\n\nend"
    pieces = chunks(Document("a", "Title", "", ("everyone",), text), embedder.count_tokens, MAX_TOKENS)
    bodies = " ".join(piece.body for piece in pieces).split()
    assert bodies == [*(f"word{n}" for n in range(500)), "```", "#", "not", "a", "heading", "```", "end"]
    assert pieces[0].heading == "Title: One"
    assert pieces[-1].heading == "Title: Two"
