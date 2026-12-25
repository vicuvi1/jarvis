"""What a question typed on the phone may not do without the PIN: put the PC to sleep, start a protocol or
show the screen. The buttons on the phone's Control page ask for the PIN; without this check the chat would
be a way around it. The companion plugin answers bus topic "phone_pin": it knows who asked."""

SEE_SCREEN = ("From the phone that needs the PIN: tap See screen under Control. After that you can also ask "
              "about the screen for five minutes.")
START_PROTOCOL = "From the phone, protocols need your PIN: start it under Control."
SLEEP = "The PC stays on: from the phone, tap Sleep under Control. It needs your PIN."


async def pin_missing(bus, request: dict) -> bool:
    """True when this turn came from the phone and its PIN isn't open now."""
    if request.get("channel") != "phone":
        return False
    question = {"request_id": request.get("request_id", ""), "open": False}
    await bus.publish("phone_pin", question)
    return not question["open"]
