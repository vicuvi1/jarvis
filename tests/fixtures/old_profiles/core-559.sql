-- Synthetic profile made by core/db.py of 559cf3e (core schema version 4).
BEGIN TRANSACTION;
CREATE TABLE audio_events (ts REAL, kind TEXT);
CREATE TABLE conversations (id INTEGER PRIMARY KEY, title TEXT);
CREATE TABLE history (
    id INTEGER PRIMARY KEY, ts REAL, role TEXT, text TEXT
, channel TEXT DEFAULT '', conversation INTEGER);
INSERT INTO "history" VALUES(1,1797368648.2828841,'user','synthetic old question 559cf3e','',NULL);
INSERT INTO "history" VALUES(2,1797368648.2831123,'assistant','synthetic old answer 559cf3e','',NULL);
CREATE VIRTUAL TABLE history_index USING fts5(
    text, content='history', content_rowid='id', tokenize='porter unicode61'
);
CREATE TABLE latency (
    id INTEGER PRIMARY KEY, ts REAL, stt TEXT, stt_ms INTEGER, llm_ms INTEGER, audio_ms INTEGER
);
CREATE TABLE mistakes (
    id INTEGER PRIMARY KEY, ts REAL, turn_id INTEGER, kind TEXT, detail TEXT, said TEXT,
    answered_by TEXT, actions TEXT, reply TEXT, reviewed REAL,
    UNIQUE (turn_id, kind, detail)
);
CREATE TABLE mistakes_seen (turn_id INTEGER);
CREATE TABLE performance (
    id INTEGER PRIMARY KEY, ts REAL, endpoint_ms INTEGER, stt_ms INTEGER, model_ms INTEGER,
    tts_ms INTEGER, output_ms INTEGER, total_ms INTEGER, cpu REAL
);
INSERT INTO "performance" VALUES(1,1.0,1,1,1,1,1,1,1.0);
CREATE TABLE pins (id INTEGER PRIMARY KEY, ts REAL, title TEXT, text TEXT UNIQUE);
CREATE TABLE question_answers (key TEXT PRIMARY KEY, ts REAL);
CREATE TABLE schema_version (component TEXT PRIMARY KEY, version INTEGER);
INSERT INTO "schema_version" VALUES('core',4);
CREATE TABLE service_errors (ts REAL, service TEXT);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO "settings" VALUES('language','"en"');
INSERT INTO "settings" VALUES('barge_in','true');
INSERT INTO "settings" VALUES('intelligence','"adaptive"');
CREATE TABLE tool_calls (
    id INTEGER PRIMARY KEY, ts REAL, plugin TEXT, tool TEXT, args TEXT, status TEXT
);
INSERT INTO "tool_calls" VALUES(1,1.0,'synthetic-559cf3e-plugin','synthetic-559cf3e-tool','synthetic-559cf3e-args','ok');
CREATE TABLE turns (
    id INTEGER PRIMARY KEY, ts REAL, how TEXT, secs REAL, heard TEXT, text TEXT,
    answered_by TEXT, actions TEXT, reply TEXT, error TEXT,
    stt_ms INTEGER, llm_ms INTEGER, audio_ms INTEGER
, endpoint_ms INTEGER, ack_ms INTEGER, router_ms INTEGER, output_ms INTEGER, interrupt_ms INTEGER);
INSERT INTO "turns" VALUES(1,1.0,'key',1.0,'synthetic-559cf3e-heard','synthetic-559cf3e-text','claude','[{"id": "c1", "name": "clock__time", "args": {}, "status": "ok"}]','synthetic-559cf3e-reply',NULL,1,1,1,1,1,1,1,1);
CREATE TABLE usage (
    id INTEGER PRIMARY KEY, ts REAL, source TEXT, model TEXT, tokens_in INTEGER,
    tokens_out INTEGER, cache_read INTEGER, cache_write INTEGER
, provider TEXT DEFAULT 'Claude', dollars REAL);
INSERT INTO "usage" VALUES(1,1.0,'synthetic-559cf3e-source','synthetic-559cf3e-model',1,1,1,1,'synthetic-559cf3e-provider',1.0);
CREATE TRIGGER history_added AFTER INSERT ON history BEGIN
    INSERT INTO history_index (rowid, text) VALUES (new.id, new.text);
END;
INSERT INTO history_index(history_index) VALUES('rebuild');
COMMIT;
