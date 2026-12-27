"""Round 3 / 04: one clock for the wait for the useful answer, a comparable table, the phone's own
timing of a sentence call, and the one experiment (the answer's sound in pieces), which is off.
Every time in here is made up: these tests check the counting, never how fast Jarvis is."""
import asyncio

import pytest

from core import latency
from core.db import connect
from plugins.companion import call_speed
from plugins.companion.call_speed import first_piece
from plugins.growth import report
from scripts import answer_bench
from tests.test_companion import companion, paired  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_latency_report import add_turn

BLANK = dict.fromkeys(latency.WHY_COLUMNS) | {"how": "voice", "answered_by": "Claude", "route": "model+tools"}
# An acknowledgement written at 550 ms, the useful answer at 6,200 ms, the sentence ended 260 ms before the turn.
SLOW = BLANK | {"endpoint_ms": 260, "filler_ms": 500, "audio_ms": 500, "output_ms": 550, "tool_ms": 700,
                "tool_done_ms": 5050, "answer_ms": 6100, "answer_output_ms": 6200}


@pytest.fixture(autouse=True)
def no_phone_timings():
    latency.forget_phone_timings()
    yield
    latency.forget_phone_timings()


def test_an_acknowledgement_at_550_and_the_answer_at_6200_is_a_wait_of_6460():
    found = latency.useful_result(SLOW)
    assert (found["ms"], found["start"], found["end"], found["outcome"]) == (6460, "speech_end", "written", "timed")
    assert found["first_sound"] == 810, "the acknowledgement is the first sound, never the answer"
    [row] = latency.answer_table([SLOW | {"ts": 1.0}])
    assert (row["n"], row["p50"], row["p90"], row["route"], row["state"]) == (1, 6460, 6460, "model+tools", "warm")


def test_each_way_of_asking_has_its_own_start_and_its_own_row():
    answer = {"answer_ms": 900, "audio_ms": 900, "output_ms": 950, "answer_output_ms": 950, "route": "model"}
    turns = [BLANK | answer | {"endpoint_ms": 260}, BLANK | answer,  # hands-free, with and without the end of speech
             BLANK | answer | {"how": "key"}, BLANK | answer | {"how": "typed"}]
    table = latency.answer_table(turns)
    assert {(row["how"], row["start"]): row["p50"] for row in table} == {
        ("voice", "speech_end"): 1210, ("voice", "turn_end"): 950, ("key", "key"): 950, ("typed", "sent"): 950}


def test_what_has_no_time_is_counted_by_why_and_a_real_zero_is_a_time():
    turns = [BLANK | {"interrupt_ms": 210}, BLANK | {"error": "The AI service didn't answer."},
             BLANK | {"error": "Gmail took too long to answer. Try again in a moment."}, BLANK,
             BLANK | {"answer_ms": 900, "answer_output_ms": 400},  # written before it was made
             BLANK | {"answered_by": "stop"},  # nothing to wait for: not in the table at all
             BLANK | {"route": "instant", "answered_by": "instant: clock", "how": "typed",
                      "answer_ms": 0, "audio_ms": 0, "output_ms": 0, "answer_output_ms": 0}]
    table = {row["route"]: row for row in latency.answer_table(turns)}
    tools = table["model+tools"]
    assert (tools["n"], tools["p50"]) == (0, None), "no invented duration"
    assert [tools[why] for why in ("cancelled", "failed", "timeout", "missing", "invalid")] == [1, 1, 1, 1, 1]
    assert (table["instant"]["n"], table["instant"]["p50"]) == (1, 0)


def test_the_first_answer_after_five_quiet_minutes_is_not_a_warm_one():
    answer = BLANK | {"answer_ms": 900, "answer_output_ms": 950, "audio_ms": 900, "output_ms": 950}
    table = latency.answer_table([answer | {"ts": 0.0}, answer | {"ts": 20.0}, answer | {"ts": 400.0}])
    assert {row["state"]: row["n"] for row in table} == {"warm": 2, "after a pause": 1}


def row(n=30, p50=1000, p90=2000, **other):
    return {"n": n, "p50": p50, "p90": p90, "dollars": 0.0, "failed": 0, "timeout": 0, "cancelled": 0,
            "missing": 0, "invalid": 0} | other


def test_a_change_replaces_the_old_way_only_with_a_clearly_lower_p90_and_nothing_worse():
    assert latency.better(row(), row(p90=1700))[0]
    assert not latency.better(row(), row(p90=1701))[0], "less than 15 % lower"
    assert not latency.better(row(), row(p90=1500, p50=1051))[0], "p50 more than 5 % higher"
    assert not latency.better(row(), row(p90=1500, failed=1))[0]
    assert not latency.better(row(), row(p90=1500, cancelled=1))[0]
    assert not latency.better(row(), row(p90=1500, dollars=0.01))[0]
    assert not latency.better(row(n=29), row(p90=1000))[0], "too few answers is no verdict"


def test_the_offline_benchmark_is_the_same_every_run_and_names_the_largest_part(capsys):
    first, second = answer_bench.fixture(), answer_bench.fixture()
    assert first == second
    table = latency.answer_table(first)
    warm = [one for one in table if one["state"] == "warm"]
    assert len(warm) == 18 and all(one["n"] >= 30 for one in warm), "30 warm answers per kind, way and language"
    assert sum(one["cancelled"] + one["failed"] + one["timeout"] for one in table) == 3
    assert any("using tools" in line for line in answer_bench.slowest(first))
    answer_bench.main.__globals__["sys"].argv = ["answer_bench.py"]
    answer_bench.main()
    said = capsys.readouterr().out
    assert said.startswith("SYNTHETIC") and "Live calls: not measured" in said
    assert not latency.phone_timings, "the made-up phone times are gone again"


def test_real_turns_are_read_only_and_split_by_a_recorded_detail(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    for number in range(62):
        ms = 2000 if number % 2 else 1000
        add_turn(db, "key", "Claude", route="model", answer_ms=ms, audio_ms=ms, output_ms=ms + 50,
                 answer_output_ms=ms + 50, speech_chunking="first_clause" if number % 2 else "current")
    db.commit()
    turns = answer_bench.real_turns(tmp_path / "jarvis.db", 600, "speech_chunking")
    found = answer_bench.tables(turns, "speech_chunking")
    assert {value: table[0]["p50"] for value, table in found.items()} == {"current": 1050, "first_clause": 2050}
    [verdict] = answer_bench.verdicts(found)
    assert "first_clause does not replace current" in verdict


PLAYED = {"id": "abcd1234efgh", "path": "socket", "outcome": "played",
          "marks": {"stop": 40, "sent": 60, "heard": 900, "text": 2300, "audio": 3400, "play": 3550}}


def test_a_sentence_call_is_timed_on_the_phones_clock_and_only_numbers_are_kept():
    assert latency.note_phone_timing(PLAYED | {"words": "what time is it", "device": "Galaxy"}, now=100.0)
    [kept] = latency.phone_timings
    assert set(kept) == {"id", "ts", "path", "outcome", "pieces", "marks"}, "nothing else is kept"
    assert not latency.note_phone_timing(PLAYED, now=101.0), "the same turn twice counts once"
    wrong = [PLAYED | {"id": "x"}, PLAYED | {"id": "other1234567", "path": "live"},
             PLAYED | {"id": "other1234567", "outcome": "fine"},
             PLAYED | {"id": "other1234567", "marks": PLAYED["marks"] | {"audio": 3600}},  # after it played
             PLAYED | {"id": "other1234567", "marks": PLAYED["marks"] | {"play": -1}},
             PLAYED | {"id": "other1234567", "marks": PLAYED["marks"] | {"play": 3550.5}},
             PLAYED | {"id": "other1234567", "marks": PLAYED["marks"] | {"words": 5}},
             PLAYED | {"id": "other1234567", "marks": {"stop": 40}},  # played without a time for it
             PLAYED | {"id": "other1234567", "outcome": "cancelled"}, "text", None]
    assert not any(latency.note_phone_timing(report) for report in wrong) and len(latency.phone_timings) == 1
    assert latency.note_phone_timing({"id": "cut000000001", "path": "voice_note", "outcome": "cancelled",
                                      "marks": {"stop": 40}}, now=102.0)
    found = latency.phone_answers(50, 200)
    assert (found["timed"], found["p50"], found["p90"]) == (1, 3550, 3550)
    assert found["largest"] == {"label": "the PC's answer", "ms": 2240}
    assert found["not_timed"] == {"cancelled": 1} and found["paths"] == {"socket": 1, "voice_note": 1}
    assert latency.phone_answers(200)["timed"] == 0 and latency.phone_answers(200)["p50"] is None


def test_only_the_newest_phone_timings_stay_in_memory():
    for number in range(latency.PHONE_KEPT + 20):
        latency.note_phone_timing(PLAYED | {"id": f"turn{number:08d}"}, now=float(number))
    assert len(latency.phone_timings) == latency.PHONE_KEPT


def test_growths_week_takes_the_phones_own_times_and_never_the_pcs(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    add_turn(db, "phone", "Claude", answer_ms=300, audio_ms=300, output_ms=320, answer_output_ms=320)
    db.execute("UPDATE turns SET ts = 1000")
    week, _ = report.week(db, 1500)
    assert week["phone"]["turns"] == 1 and week["phone"]["timed"] == 0, "the PC's times say nothing about the phone"
    latency.note_phone_timing(PLAYED, now=1200.0)
    latency.note_phone_timing(PLAYED | {"id": "later0000001"}, now=1600.0)  # after this week
    week, _ = report.week(db, 1500)
    assert (week["phone"]["timed"], week["phone"]["p50"]) == (1, 3550)


async def test_the_phone_reports_a_turn_once_and_nothing_in_private_chat(companion):  # noqa: F811
    headers = await paired(companion)
    assert (await companion.client.post("/api/call/timing", json=PLAYED)).status == 401, "only a paired phone"
    assert (await companion.client.post("/api/call/timing", json=PLAYED, headers=headers)).status == 204
    assert (await companion.client.post("/api/call/timing", json=PLAYED, headers=headers)).status == 400
    assert (await companion.client.post("/api/call/timing", json={"id": "x"}, headers=headers)).status == 400
    assert len(latency.phone_timings) == 1
    companion.manager.private = True
    other = PLAYED | {"id": "private00001"}
    assert (await companion.client.post("/api/call/timing", json=other, headers=headers)).status == 204
    assert len(latency.phone_timings) == 1, "private chat collects nothing"
    assert (await companion.client.get("/timing.js")).status == 200


@pytest.mark.parametrize("text, first", [
    ("It is ten past six. You have two meetings today.", "It is ten past six."),
    ("That does not work. Try the other cable.", "That does not work."),
    ("Dr. Popescu called at 3.5 past. He will call again.", "Dr. Popescu called at 3.5 past."),
    ("J. Smith wrote on 25. December about it. Nothing else.", "J. Smith wrote on 25. December about it."),
    ("Trenul pleacă în cinci minute. Următorul este la opt.", "Trenul pleacă în cinci minute."),
    ("It costs 3.50 dollars, e.g. at the kiosk.", ""),
    ("Yes. It is done now.", ""),  # too short a first sentence to be worth a sound of its own
    ("One sentence only, with a comma.", ""),
    ("First part here. Second part.\n---\n| a | b |", "First part here."),
    ("", ""),
])
def test_the_first_piece_is_a_whole_sentence_and_never_cuts_a_name_or_a_number(text, first):
    piece, rest = first_piece(text)
    assert piece == first
    if first:
        assert rest and "---" not in rest and f"{piece} {rest}" in " ".join(text.split("\n---")[0].split())


ANSWER = "It is ten past six. You have two meetings today."


@pytest.fixture
async def on_a_call(companion, monkeypatch):  # noqa: F811
    """A paired phone on the call's socket; the voice is a stand-in that says what it was asked to speak."""
    headers = await paired(companion, "1111")
    companion.spoken, companion.voice_fails = [], ""

    async def speak(text, language=""):
        companion.spoken.append(text)
        return b"" if text == companion.voice_fails else text.encode()

    async def on_ask(question):
        await companion.manager.bus.publish("reply", {"text": ANSWER, "channel": "phone", "request_id": question["request_id"]})

    async def connect_socket(query=""):
        ticket = (await (await companion.client.post("/api/call/ticket", headers=headers)).json())["ticket"]
        ws = await companion.client.ws_connect(f"/api/call/ws?ticket={ticket}{query}")
        assert (await ws.receive_json())["state"] == "listening"
        return ws

    monkeypatch.setattr(companion, "speak", speak)
    stop = companion.manager.bus.subscribe("ask", on_ask, background=True)
    companion.headers, companion.socket = headers, connect_socket
    yield companion
    stop()


async def sounds(ws, ask="What time is it?") -> tuple[list[bytes], dict]:
    """The sounds one question brings, and the message that ends them."""
    await ws.send_json({"type": "text", "text": ask})
    heard = []
    while True:
        message = await ws.receive(timeout=5)
        if isinstance(message.data, bytes):
            heard.append(message.data)
        elif (said := message.json()).get("type") == "audio_end":
            return heard, said


async def test_the_answers_sound_comes_whole_unless_the_setting_and_the_page_both_want_pieces(on_a_call):
    whole = [ANSWER.encode()]
    ws = await on_a_call.socket("&v=2")
    assert (await sounds(ws))[0] == whole, "off, as shipped"
    await ws.send_json({"type": "can", "pieces": True})
    assert (await sounds(ws))[0] == whole, "the page asks, the setting is off"
    on_a_call.ctx.settings.set("voice_in_pieces", True)
    heard, end = await sounds(ws)
    assert heard == [b"It is ten past six.", b"You have two meetings today."]
    assert end["has_audio"] and end["voice"] == "pc" and end["language"] == "en"
    await ws.close()
    old_page = await on_a_call.socket("&v=2")
    assert (await sounds(old_page))[0] == whole, "a page that never asked gets the whole answer"
    await old_page.send_json({"type": "can", "pieces": True})
    on_a_call.ctx.settings.set("voice_in_pieces", False)  # the way back
    assert (await sounds(old_page))[0] == whole
    await old_page.close()


async def test_a_first_piece_without_sound_falls_back_to_the_whole_answer(on_a_call):
    on_a_call.ctx.settings.set("voice_in_pieces", True)
    ws = await on_a_call.socket("&v=2")
    await ws.send_json({"type": "can", "pieces": True})
    on_a_call.voice_fails = "It is ten past six."  # only the first piece has no sound
    heard, end = await sounds(ws)
    assert on_a_call.spoken == ["It is ten past six.", ANSWER] and heard == [ANSWER.encode()] and end["has_audio"]
    await ws.close()


async def test_stopping_between_two_pieces_sends_no_more_sound(on_a_call, monkeypatch):
    on_a_call.ctx.settings.set("voice_in_pieces", True)
    ws = await on_a_call.socket("&v=2")
    await ws.send_json({"type": "can", "pieces": True})
    second = asyncio.Event()

    async def slow(text, language=""):
        if text.startswith("You have"):
            second.set()
            await asyncio.sleep(30)
        return text.encode()

    monkeypatch.setattr(on_a_call, "speak", slow)
    await ws.send_json({"type": "text", "text": "What time is it?"})
    await asyncio.wait_for(second.wait(), 5)
    await ws.send_json({"type": "interrupt"})
    seen = []
    while not seen or seen[-1] != {"type": "status", "state": "listening"}:
        message = await ws.receive(timeout=5)
        seen.append(message.data if isinstance(message.data, bytes) else message.json())
    assert [one for one in seen if isinstance(one, bytes)] == [b"It is ten past six."]
    assert not any(isinstance(one, dict) and one.get("type") == "audio_end" for one in seen)
    await ws.close()


async def test_a_page_from_before_the_voice_rules_gets_silence_in_place_of_no_sound(on_a_call):
    on_a_call.voice_fails = ANSWER
    new = await on_a_call.socket("&v=2")
    heard, end = await sounds(new)
    assert heard == [] and not end["has_audio"] and end["voice"] in ("text", "phone")
    await new.close()
    old = await on_a_call.socket()
    heard, end = await sounds(old)
    assert len(heard) == 1 and heard[0] and heard[0] != ANSWER.encode() and end["has_audio"], "silence, so nothing is read out"
    await old.close()


def test_the_experiment_is_off_and_is_a_setting_of_the_phone_app():
    import json
    from pathlib import Path

    settings = json.loads((Path(call_speed.__file__).parent / "plugin.json").read_text(encoding="utf-8"))["settings"]
    assert settings["voice_in_pieces"]["default"] is False

