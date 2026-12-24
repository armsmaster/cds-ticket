CREATE TABLE IF NOT EXISTS trades (
    clearing text PRIMARY KEY,
    trade_date date NOT NULL,
    details jsonb NOT NULL,
    source_sha256 char(64) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (clearing, trade_date)
);

CREATE TABLE IF NOT EXISTS tickets (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    clearing text NOT NULL UNIQUE,
    trade_date date NOT NULL,
    serial integer NOT NULL CHECK (serial > 0),
    portfolio text NOT NULL,
    dealer text NOT NULL,
    filename text NOT NULL,
    document bytea NOT NULL CHECK (octet_length(document) > 0),
    UNIQUE (trade_date, serial),
    FOREIGN KEY (clearing, trade_date) REFERENCES trades (clearing, trade_date)
);
