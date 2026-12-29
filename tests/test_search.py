import psycopg
import pytest

from assistant.documents import Document
from assistant.embedding import Embedder
from assistant.ingest import ingest
from assistant.search import Method, search


def note(path: str, group: str, text: str) -> Document:
    return Document(path, f"Note {path}", f"https://x/{path}", (group,), text)


def found(
    connection: psycopg.Connection, embedder: Embedder, question: str, *groups: str, method: Method = Method.COMBINED
) -> list[str]:
    return [p.document_id for p in search(connection, embedder, question, groups, 5, method).passages]


@pytest.mark.parametrize("method", Method)
def test_only_the_right_group_finds_a_note(connection: psycopg.Connection, embedder: Embedder, method: Method) -> None:
    ingest(connection, embedder, "notes", [note("a", "billing", "Refunds over 25000 go to the finance lead.")])
    question = "refunds over 25000"
    assert found(connection, embedder, question, "billing", method=method) == ["notes/a"]
    assert found(connection, embedder, question, "security", method=method) == []
    assert found(connection, embedder, question, method=method) == []


@pytest.mark.parametrize("method", Method)
def test_forbidden_notes_do_not_push_out_allowed_ones(
    connection: psycopg.Connection, embedder: Embedder, method: Method
) -> None:
    # 60 better matches than the only one that this person may read.
    secret = [note(f"s{n}", "billing", f"Refund refund refund policy {n}") for n in range(60)]
    ingest(connection, embedder, "notes", [*secret, note("open", "everyone", "Ask billing about a refund, not us.")])
    assert found(connection, embedder, "refund policy", method=method) == ["notes/open"]


def test_permission_change_works_at_once(connection: psycopg.Connection, embedder: Embedder) -> None:
    ingest(connection, embedder, "notes", [note("a", "everyone", "The discount table")])
    assert found(connection, embedder, "discount table") == ["notes/a"]
    ingest(connection, embedder, "notes", [note("a", "billing", "The discount table")])
    assert found(connection, embedder, "discount table") == []


def test_long_article_appears_once(connection: psycopg.Connection, embedder: Embedder) -> None:
    long = "\n\n".join(f"## Part {n}\n\nHow to mute a noisy channel." for n in range(20))
    ingest(connection, embedder, "notes", [note("long", "everyone", long), note("b", "everyone", "Mute a person.")])
    assert sorted(found(connection, embedder, "mute a channel")) == ["notes/b", "notes/long"]


@pytest.mark.parametrize("question", ["'; DROP TABLE documents; --", "a & | ! (b", "the of", "?!", "🙂", "x' \\ y"])
def test_odd_questions_do_no_harm(connection: psycopg.Connection, embedder: Embedder, question: str) -> None:
    ingest(connection, embedder, "notes", [note("a", "everyone", "Some text")])
    assert found(connection, embedder, question) == ["notes/a"]


@pytest.mark.parametrize(
    ("question", "confident"),
    [("How do I mute a channel?", True), ("What is the capital of Australia?", False), ("ERR_TOPIC_9x7", True)],
)
def test_says_when_it_is_unsure(
    connection: psycopg.Connection, embedder: Embedder, question: str, confident: bool
) -> None:
    text = "Open the channel menu and choose Mute. If you see ERR_TOPIC_9x7 then try again later."
    ingest(connection, embedder, "notes", [note("a", "everyone", text)])
    result = search(connection, embedder, question, [])
    assert result.confident == confident
    assert len(result.passages) == 1


def test_unsure_when_only_a_forbidden_document_answers(connection: psycopg.Connection, embedder: Embedder) -> None:
    # Being sure without showing why would reveal that the document exists.
    ingest(
        connection,
        embedder,
        "notes",
        [note("a", "billing", "The discount table for schools"), note("b", "everyone", "Mute a noisy channel")],
    )
    assert not search(connection, embedder, "discount table for schools", []).confident
    assert search(connection, embedder, "discount table for schools", ["billing"]).confident


def test_the_solution_comes_with_the_question(connection: psycopg.Connection, embedder: Embedder) -> None:
    text = "## Question\n\nThe phone does not ring.\n\n## Solution\n\nSwitch off battery saving.\n\n## Later\n\nThanks!"
    ingest(connection, embedder, "tickets", [note("1", "everyone", text)])
    [passage] = search(connection, embedder, "phone does not ring", []).passages
    assert passage.heading == "Note 1: Question"
    assert passage.body == "The phone does not ring.\n\nNote 1: Solution\nSwitch off battery saving."
