"""Starts a workflow in the user's n8n, through the address of its Webhook node.

The request is sent once and never repeated: a second one would run the workflow twice.
"""
from urllib.parse import urlsplit

import aiohttp

from plugins.protocols.hands import CantDo

THIS_PC = {"localhost", "127.0.0.1", "::1"}
KEY_HEADER = "X-Jarvis-Key"
ANSWER_WITHIN_SECS = 60


def check_address(url: str) -> str:
    """The address, or CantDo with what is wrong with it."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        host = None
    if not host or parts.username or parts.password:
        raise CantDo("Copy the Production URL from the Webhook node in n8n.")
    if parts.scheme != "https" and not (parts.scheme == "http" and host in THIS_PC):
        raise CantDo("The address must start with https, or be n8n on this PC.")
    if "/webhook-test/" in parts.path:
        raise CantDo("That is the Test URL, which works only once. Copy the Production URL.")
    return url


async def run_workflow(name: str, url: str, data: dict, key: str = ""):
    """Returns when n8n has answered. CantDo says what went wrong."""
    headers = {KEY_HEADER: key} if key else {}
    timeout = aiohttp.ClientTimeout(total=ANSWER_WITHIN_SECS)
    try:
        async with (
            aiohttp.ClientSession(timeout=timeout, headers=headers) as session,
            session.post(url, json=data, allow_redirects=False) as response,
        ):
            status = response.status
    except TimeoutError:
        raise CantDo("n8n didn't answer within a minute. The workflow may still be running.") from None
    except (aiohttp.ClientError, OSError, ValueError):
        raise CantDo("I can't reach n8n. Is it running?") from None
    if status in (401, 403):
        raise CantDo("n8n didn't accept the key. Check it in Settings, under protocols.")
    if status == 404:
        raise CantDo("n8n has no workflow at that address. Publish it, and set its Webhook node "
                     "to POST.")
    if status >= 300:
        raise CantDo(f"The workflow {name} failed in n8n.")
