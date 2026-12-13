ALTER TABLE segments ADD COLUMN comparison TEXT;
CREATE TABLE signal_windows (
    job INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    start REAL NOT NULL,
    metrics TEXT NOT NULL,
    PRIMARY KEY (job, start)
);
