-- Persistent roll light-inspection orders and immutable tickets.
CREATE TABLE roll_inspection_orders (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    status TEXT NOT NULL DEFAULT 'accepted'
        CHECK (status IN ('accepted', 'issued', 'failed')),
    take TEXT NOT NULL REFERENCES takes(code)
        CHECK (length(take) BETWEEN 1 AND 500),
    card TEXT NOT NULL REFERENCES white_cards(code)
        CHECK (length(card) BETWEEN 1 AND 60),
    card_revision INTEGER NOT NULL CHECK (card_revision >= 1),
    roll_code TEXT NOT NULL CHECK (length(roll_code) BETWEEN 1 AND 120),
    total_frames INTEGER NOT NULL CHECK (total_frames BETWEEN 1 AND 1000000),
    black_frames INTEGER CHECK (black_frames IS NULL OR black_frames BETWEEN 0 AND 1000000),
    textured_frames INTEGER CHECK (textured_frames IS NULL OR textured_frames BETWEEN 0 AND 1000000),
    reshoot_band TEXT,
    reshoot_frame TEXT,
    reshoot_asset TEXT,
    request_digest TEXT NOT NULL CHECK (length(request_digest) = 64),
    request_snapshot TEXT NOT NULL,
    card_snapshot TEXT NOT NULL,
    ticket_snapshot TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    issued_at TEXT
);
CREATE INDEX roll_inspection_lookup
    ON roll_inspection_orders (take, card, status, code);
CREATE INDEX roll_inspection_roll_lookup
    ON roll_inspection_orders (roll_code, code);
