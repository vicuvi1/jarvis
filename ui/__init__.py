"""Desktop app. Importing core.log first makes stderr UTF-8 before Pipecat prints its banner.
STARTED_AT is when the app began loading, for the startup times in the log."""
import time

STARTED_AT = time.perf_counter()

import core.log  # noqa: F401
