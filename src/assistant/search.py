"""Finds passages for a question, among the documents that a person may read."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

import psycopg

from assistant.documents import EVERYONE
from assistant.embedding import Embedder

# When no document is at least this similar to the question, there is probably no
# answer. The nearest documents are still shown to a person, but marked as unsure.
# Chosen with eval/questions: it marks 7 of 10 questions without an answer.
LEAST_SIMILARITY = 0.31
CANDIDATES = 50  # documents taken from each list before combining


class Method(StrEnum):
    KEYWORD = "keyword"
    VECTOR = "vector"
    COMBINED = "combined"


@dataclass(frozen=True)
class Passage:
    document_id: str
    title: str
    url: str
    heading: str
    body: str


@dataclass(frozen=True)
class Result:
    confident: bool  # False: probably no document answers the question
    passages: list[Passage]


# Both lists start from the allowed rows. So a forbidden document cannot appear,
# and cannot push an allowed one out of the list either.
#
# Any word of the question may match, because people write whole sentences.
# But a word such as "see" is everywhere and brings in documents about something
# else. So only words found in at most 1% of the allowed documents count (or in
# three, for a small collection), and rarer words count more.
#
# A document takes its best place in each list. The places are combined, not the
# scores, because the two scores mean different things. 60 is the usual constant
# for this ("reciprocal rank fusion"). The keyword list counts half, because people
# seldom use the words of the document. See docs/search-comparison.md.
_SEARCH = """
WITH allowed AS MATERIALIZED (
    SELECT c.document_id, c.position, c.words, c.embedding
    FROM chunks c JOIN documents d ON d.id = c.document_id
    WHERE d.groups && %(groups)s::text[]
), answerable AS (
    -- An exact setting or error code is unlike any sentence, but its words are all there.
    SELECT coalesce(bool_or(
        1 - (embedding <=> %(embedding)s::vector) >= %(least_similarity)s
        OR words @@ plainto_tsquery('english', %(question)s)
    ), false) AS yes FROM allowed
), matches AS (
    SELECT document_id, position, lexeme, ts_rank(allowed.words, quote_literal(lexeme)::tsquery, 1) AS rank
    FROM unnest(to_tsvector('english', %(question)s)) JOIN allowed ON allowed.words @@ quote_literal(lexeme)::tsquery
    WHERE %(keyword)s
), rarity AS (
    SELECT lexeme, ln(1 + (SELECT count(*) FROM allowed)::float / count(*)) AS weight
    FROM matches GROUP BY lexeme
    HAVING count(DISTINCT document_id) <= greatest(3, 0.01 * (SELECT count(DISTINCT document_id) FROM allowed))
), scored AS (
    SELECT 'keyword' AS list, document_id, position, sum(rank * weight) AS score
    FROM matches JOIN rarity USING (lexeme) GROUP BY document_id, position
    UNION ALL
    SELECT 'vector', document_id, position, 1 - (embedding <=> %(embedding)s::vector) FROM allowed WHERE %(vector)s
), best AS (
    SELECT DISTINCT ON (list, document_id) * FROM scored ORDER BY list, document_id, score DESC, position
), placed AS (
    SELECT *, row_number() OVER (PARTITION BY list ORDER BY score DESC, document_id) AS place FROM best
), found AS (
    -- When the lists prefer different passages, show the one from the better place.
    SELECT document_id,
        sum((CASE list WHEN 'keyword' THEN 0.5 ELSE 1.0 END) / (60 + place)) AS score,
        (array_agg(position ORDER BY place, list DESC))[1] AS position
    FROM placed WHERE place <= %(candidates)s GROUP BY document_id
)
SELECT d.id, d.title, d.url, c.heading, around.body, (SELECT yes FROM answerable)
FROM found JOIN chunks c USING (document_id, position) JOIN documents d ON d.id = document_id
CROSS JOIN LATERAL (
    -- The pieces before and after come along. The question may match the
    -- description of a problem, while the solution is in the next piece.
    SELECT string_agg(CASE WHEN n.heading = c.heading THEN n.body ELSE n.heading || E'\\n' || n.body END,
        E'\\n\\n' ORDER BY n.position) AS body
    FROM chunks n WHERE n.document_id = c.document_id AND n.position BETWEEN c.position - 1 AND c.position + 1
) AS around
ORDER BY found.score DESC, d.id LIMIT %(limit)s
"""


def search(
    connection: psycopg.Connection,
    embedder: Embedder,
    question: str,
    groups: Iterable[str],
    limit: int = 5,
    method: Method = Method.COMBINED,
) -> Result:
    rows = connection.execute(
        _SEARCH,
        {
            "question": question,
            "embedding": str(embedder.embed([question])[0]),
            "groups": [EVERYONE, *groups],
            "candidates": CANDIDATES,
            "least_similarity": LEAST_SIMILARITY,
            "keyword": method != Method.VECTOR,
            "vector": method != Method.KEYWORD,
            "limit": limit,
        },
    ).fetchall()
    return Result(any(confident for *_, confident in rows), [Passage(*row) for *row, _ in rows])
