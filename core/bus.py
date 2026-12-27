"""A small async event bus: plugins and the app publish and subscribe to named topics."""
from collections import defaultdict
from collections.abc import Awaitable, Callable

from loguru import logger

from core.loops import spawn

Handler = Callable[[object], Awaitable[None]]


class EventBus:
    """publish("timer.done", data) calls every async handler subscribed to "timer.done".

    Handlers run one after another and publish waits for them, because some topics need
    it: "phone_reply" and "ask_yes" handlers fill in or act on the dict they get before the
    publisher goes on, and many tests check what a handler did right after publish. A
    handler that talks to the network (ntfy, Telegram) subscribes with background=True: it
    runs as its own task, so a slow server never holds up whoever published. A failing
    handler is logged and skipped.
    """

    def __init__(self):
        self._handlers: dict[str, list[tuple[Handler, bool]]] = defaultdict(list)

    def subscribe(self, topic: str, handler: Handler, background: bool = False) -> Callable[[], None]:
        """Returns a function that unsubscribes the handler."""
        entry = (handler, background)
        self._handlers[topic].append(entry)

        def unsubscribe():
            handlers = self._handlers[topic]
            if entry in handlers:
                handlers.remove(entry)

        return unsubscribe

    async def publish(self, topic: str, data: object = None):
        for handler, background in list(self._handlers[topic]):
            if background:
                spawn(handler(data), f"{topic} handler")
                continue
            try:
                await handler(data)
            except Exception:  # noqa: BLE001
                logger.exception(f"Event handler for {topic!r} failed")
