from brain.confirm import ConfirmGate, PendingAction


async def nothing() -> str:
    return ""


def test_gate_reports_the_question_and_its_end():
    seen = []
    gate = ConfirmGate(lambda prompt, preview: seen.append(prompt))
    gate.ask(PendingAction(prompt="Send the email?", run=nothing, from_tool=True))
    gate.take()
    assert seen == ["Send the email?", None]


def test_taking_with_nothing_pending_reports_nothing():
    seen = []
    gate = ConfirmGate(lambda prompt, preview: seen.append(prompt))
    gate.take()
    assert seen == []
