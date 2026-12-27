"""The one definition of the wait."""


def useful_write(turn):
    return turn["answer_output_ms"] + (turn["endpoint_ms"] or 0)


def useful_result(turn):
    return {"ms": useful_write(turn)}
