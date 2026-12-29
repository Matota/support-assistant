"""Finds passages for a question, among the documents that a person may read."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

import psycopg

from assistant.documents import EVERYONE
from assistant.embedding import Embedder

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
SELECT d.id, d.title, d.url, c.heading, c.body
FROM found JOIN chunks c USING (document_id, position) JOIN documents d ON d.id = document_id
ORDER BY found.score DESC, d.id LIMIT %(limit)s
"""


def search(
    connection: psycopg.Connection,
    embedder: Embedder,
    question: str,
    groups: Iterable[str],
    limit: int = 5,
    method: Method = Method.COMBINED,
) -> list[Passage]:
    rows = connection.execute(
        _SEARCH,
        {
            "question": question,
            "embedding": str(embedder.embed([question])[0]),
            "groups": [EVERYONE, *groups],
            "candidates": CANDIDATES,
            "keyword": method != Method.VECTOR,
            "vector": method != Method.KEYWORD,
            "limit": limit,
        },
    )
    return [Passage(*row) for row in rows]
