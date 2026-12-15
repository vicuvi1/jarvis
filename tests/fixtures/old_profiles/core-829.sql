-- Synthetic profile made by core/db.py of 829a855 (core schema version 6).
BEGIN TRANSACTION;
CREATE TABLE audio_events (ts REAL, kind TEXT);
CREATE TABLE conversations (id INTEGER PRIMARY KEY, title TEXT);
CREATE TABLE history (
    id INTEGER PRIMARY KEY, ts REAL, role TEXT, text TEXT
, channel TEXT DEFAULT '', conversation INTEGER);
INSERT INTO "history" VALUES(1,1797368649.6869085,'user','synthetic old question 829a855','',NULL);
INSERT INTO "history" VALUES(2,1797368649.6871605,'assistant','synthetic old answer 829a855','',NULL);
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
, turn_id INTEGER, route TEXT, total_basis TEXT, invalid TEXT);
INSERT INTO "performance" VALUES(1,1.0,1,1,1,1,1,1,1.0,1,'model','release_to_write',NULL);
CREATE TABLE pins (id INTEGER PRIMARY KEY, ts REAL, title TEXT, text TEXT UNIQUE);
CREATE TABLE question_answers (key TEXT PRIMARY KEY, ts REAL);
CREATE TABLE schema_version (component TEXT PRIMARY KEY, version INTEGER);
INSERT INTO "schema_version" VALUES('core',6);
CREATE TABLE service_errors (ts REAL, service TEXT);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO "settings" VALUES('language','"en"');
INSERT INTO "settings" VALUES('barge_in','true');
INSERT INTO "settings" VALUES('intelligence','"adaptive"');
CREATE TABLE tool_calls (
    id INTEGER PRIMARY KEY, ts REAL, plugin TEXT, tool TEXT, args TEXT, status TEXT
, reason TEXT);
INSERT INTO "tool_calls" VALUES(1,1.0,'synthetic-829a855-plugin','synthetic-829a855-tool','synthetic-829a855-args','ok',NULL);
CREATE TABLE turns (
    id INTEGER PRIMARY KEY, ts REAL, how TEXT, secs REAL, heard TEXT, text TEXT,
    answered_by TEXT, actions TEXT, reply TEXT, error TEXT,
    stt_ms INTEGER, llm_ms INTEGER, audio_ms INTEGER
, endpoint_ms INTEGER, ack_ms INTEGER, router_ms INTEGER, output_ms INTEGER, interrupt_ms INTEGER, request_ms INTEGER, tool_ms INTEGER, tool_done_ms INTEGER, answer_text_ms INTEGER, synthesis_ms INTEGER, answer_synthesis_ms INTEGER, filler_ms INTEGER, answer_ms INTEGER, route TEXT, build TEXT, tts_engine TEXT, cache_hit INTEGER, fallback TEXT, language TEXT);
INSERT INTO "turns" VALUES(1,1.0,'key',1.0,'synthetic-829a855-heard','synthetic-829a855-text','claude','[{"id": "c1", "name": "clock__time", "args": {}, "status": "ok"}]','synthetic-829a855-reply',NULL,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,'model','synthetic-829a855-build','synthetic-829a855-tts_engine',1,'synthetic-829a855-fallback','synthetic-829a855-language');
CREATE TABLE usage (
    id INTEGER PRIMARY KEY, ts REAL, source TEXT, model TEXT, tokens_in INTEGER,
    tokens_out INTEGER, cache_read INTEGER, cache_write INTEGER
, provider TEXT DEFAULT 'Claude', dollars REAL);
INSERT INTO "usage" VALUES(1,1.0,'synthetic-829a855-source','synthetic-829a855-model',1,1,1,1,'synthetic-829a855-provider',1.0);
CREATE TRIGGER history_added AFTER INSERT ON history BEGIN
    INSERT INTO history_index (rowid, text) VALUES (new.id, new.text);
END;
INSERT INTO history_index(history_index) VALUES('rebuild');
COMMIT;
