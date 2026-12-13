CREATE TABLE recordings (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, hash TEXT NOT NULL UNIQUE,
 created REAL NOT NULL, duration REAL NOT NULL, size INTEGER NOT NULL,
 metadata TEXT NOT NULL, ext TEXT NOT NULL
);
CREATE TABLE jobs (
 id INTEGER PRIMARY KEY AUTOINCREMENT, recording TEXT NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,
 options TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('queued','processing','completed','failed','cancelled')),
 created REAL NOT NULL, started REAL, elapsed REAL DEFAULT 0, position REAL DEFAULT 0,
 device TEXT, compute TEXT, language TEXT, error TEXT, note TEXT, version INTEGER DEFAULT 0
);
CREATE INDEX job_by_recording ON jobs(recording,id);
CREATE INDEX job_queue ON jobs(status,id);
CREATE TABLE segments (
 job INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE, sequence INTEGER NOT NULL,
 start REAL NOT NULL, end REAL NOT NULL, original TEXT NOT NULL, text TEXT NOT NULL,
 words TEXT NOT NULL, PRIMARY KEY(job,sequence)
);
CREATE TABLE revisions (
 id INTEGER PRIMARY KEY, job INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
 created REAL NOT NULL, changes TEXT NOT NULL
);
CREATE TABLE preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE activity (id INTEGER PRIMARY KEY, created REAL NOT NULL, message TEXT NOT NULL);
