CREATE TABLE IF NOT EXISTS a2a.__PREFIX___tasks (
    id text PRIMARY KEY, key text UNIQUE NOT NULL, payload text NOT NULL,
    state text NOT NULL DEFAULT 'queued', owner text,
    lease double precision NOT NULL DEFAULT 0, result text, waiting text, followup text
);
CREATE INDEX IF NOT EXISTS __PREFIX___ready ON a2a.__PREFIX___tasks (state, lease);
CREATE TABLE IF NOT EXISTS a2a.__PREFIX___corrective_attempts (
    case_id text NOT NULL, attempt integer NOT NULL, task_id text NOT NULL,
    PRIMARY KEY (case_id, attempt)
);
CREATE TABLE IF NOT EXISTS a2a.__PREFIX___steps (
    task text NOT NULL REFERENCES a2a.__PREFIX___tasks(id),
    name text NOT NULL, value text NOT NULL, PRIMARY KEY (task, name)
);
CREATE TABLE IF NOT EXISTS a2a.__PREFIX___deliveries (
    sequence bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    id text PRIMARY KEY, task_id text NOT NULL REFERENCES a2a.__PREFIX___tasks(id),
    path text NOT NULL, payload text NOT NULL, sent integer NOT NULL DEFAULT 0,
    failures integer NOT NULL DEFAULT 0, retry_at double precision NOT NULL DEFAULT 0,
    owner text, lease double precision NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS __PREFIX___pending ON a2a.__PREFIX___deliveries (task_id, sequence)
    WHERE sent=0;
CREATE TABLE IF NOT EXISTS a2a.__PREFIX___events (
    id text PRIMARY KEY, kind text NOT NULL, payload text NOT NULL, sent integer NOT NULL DEFAULT 0
);
