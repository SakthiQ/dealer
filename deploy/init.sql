CREATE TABLE IF NOT EXISTS reviews (
 id uuid PRIMARY KEY, created timestamptz DEFAULT now(), status text NOT NULL DEFAULT 'queued',
 document bytea NOT NULL, report jsonb, error text, attempts int DEFAULT 0,
 note text, reviewed_at timestamptz
);

ALTER TABLE reviews
    ADD COLUMN IF NOT EXISTS parent_id uuid REFERENCES reviews(id),
    ADD COLUMN IF NOT EXISTS correction jsonb,
    ADD COLUMN IF NOT EXISTS acknowledged boolean DEFAULT false;

ALTER TABLE reviews ADD COLUMN IF NOT EXISTS owner_token uuid,
 ADD COLUMN IF NOT EXISTS heartbeat timestamptz,
 ADD COLUMN IF NOT EXISTS retry_key uuid;
CREATE TABLE IF NOT EXISTS review_events (
 seq bigserial PRIMARY KEY, review_id uuid NOT NULL REFERENCES reviews(id),
 event_id text UNIQUE NOT NULL, body jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS event_order ON review_events(review_id,seq);
CREATE SEQUENCE IF NOT EXISTS bug_ids START 9;
CREATE TABLE IF NOT EXISTS issues (
 id bigint PRIMARY KEY DEFAULT nextval('bug_ids'), body jsonb NOT NULL,
 version integer NOT NULL DEFAULT 1, updated timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS issue_history (
 issue_id bigint REFERENCES issues(id), version integer, actor text NOT NULL,
 changed timestamptz DEFAULT now(), body jsonb NOT NULL, PRIMARY KEY(issue_id,version)
);
CREATE TABLE IF NOT EXISTS incidents (
 id bigserial PRIMARY KEY, review_id uuid REFERENCES reviews(id), token uuid UNIQUE,
 issue_id bigint REFERENCES issues(id), stage text, code text, recorded timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS login_failures (
 client text NOT NULL, failed_at double precision NOT NULL
);
CREATE INDEX IF NOT EXISTS login_failure_client ON login_failures(client,failed_at);
