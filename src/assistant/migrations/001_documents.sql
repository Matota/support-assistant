CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
    id           text PRIMARY KEY, -- source and path, such as 'help-center/mute-a-topic'
    source       text NOT NULL,
    title        text NOT NULL,
    url          text NOT NULL,
    -- Who may read it: anybody in one of these groups. A document without a
    -- group would be invisible, so that is refused as a mistake.
    groups       text[] NOT NULL CHECK (cardinality(groups) > 0),
    content_hash text NOT NULL,
    updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON documents (source);

CREATE TABLE chunks (
    document_id text NOT NULL REFERENCES documents ON DELETE CASCADE,
    position    int NOT NULL,
    heading     text NOT NULL, -- title and section
    body        text NOT NULL,
    embedding   vector(384) NOT NULL,
    words       tsvector NOT NULL GENERATED ALWAYS AS (
        setweight(to_tsvector('english', heading), 'A') || to_tsvector('english', body)
    ) STORED,
    PRIMARY KEY (document_id, position)
);
CREATE INDEX ON chunks USING gin (words);
-- There is no vector index on purpose. One would find the nearest chunks first
-- and remove the forbidden ones afterwards, so an agent with few rights could
-- get too few results. Comparing every allowed chunk is exact, and fast enough
-- for tens of thousands.
