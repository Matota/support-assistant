-- One row for each helpdesk ticket. It is the queue, the draft and the record
-- of who approved what.
CREATE TABLE tickets (
    id            bigint PRIMARY KEY, -- the number in the helpdesk
    state         text NOT NULL DEFAULT 'new'
        CHECK (state IN ('new', 'drafted', 'approved', 'sent', 'rejected')),
    -- The queue. A worker that takes a ticket moves next_try ahead, so that the
    -- ticket comes back by itself if the worker dies.
    attempts      int NOT NULL DEFAULT 0,
    next_try      timestamptz NOT NULL DEFAULT now(),
    gave_up       boolean NOT NULL DEFAULT false,
    last_error    text,

    subject       text,
    question      text,
    draft         text,  -- NULL when the documents do not answer the question
    missing       text,  -- what the agent should know about that
    sources       jsonb NOT NULL DEFAULT '[]',
    model         text,
    input_tokens  int,
    output_tokens int,

    reviewer      text,
    reviewed_at   timestamptz,
    final         text,  -- the text as approved, after the person's changes
    reject_reason text,
    note_id       bigint,

    created_at    timestamptz NOT NULL DEFAULT now(),
    CHECK (state NOT IN ('approved', 'sent') OR (reviewer IS NOT NULL AND final IS NOT NULL))
);
CREATE INDEX ON tickets (next_try) WHERE state IN ('new', 'approved') AND NOT gave_up;
