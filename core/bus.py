"""A small async event bus: plugins and the app publish and subscribe to named topics."""
from collections import defaultdict
from collections.abc import Awaitable, Callable

from loguru import logger

Handler = Callable[[object], Awaitable[None]]


class EventBus:
    """publish("timer.done", data) calls every async handler subscribed to "timer.done".

    A failing handler is logged and skipped; the others still run.
    """

    def __init__(self):
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, topic: str, handler: Handler) -> Callable[[], None]:
        """Returns a function that unsubscribes the handler."""
        self._handlers[topic].append(handler)
        return lambda: self._handlers[topic].remove(handler)

    async def publish(self, topic: str, data: object = None):
        for handler in list(self._handlers[topic]):
            try:
                await handler(data)
            except Exception:  # noqa: BLE001
                logger.exception(f"Event handler for {topic!r} failed")
