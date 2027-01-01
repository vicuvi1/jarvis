"""One way to ask a language model outside the voice pipeline: Claude (the Anthropic API) or
any OpenAI-compatible provider the user added (core/providers.py).

Messages and replies use Claude's shape on both: a reply's content is a list of blocks with
.type "text" (.text) or "tool_use" (.id, .name, .input), and tool results go back as
{"type": "tool_result", ...} blocks. The OpenAI branch converts to its format and back. Usage is
logged here, so callers don't. Transport errors become one LLMError; a refusal is not an
error, it comes back as stop_reason "refusal".

Boring on purpose: two branches, no provider plugins. The voice LLM doesn't use this (Pipecat's
AnthropicLLMService stays)."""
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from types import SimpleNamespace

import anthropic
import httpx2
import openai

from core import providers
from core.settings import env_var
from core.usage import cost

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Opus and Sonnet always think, and refuse a request whose earlier messages were changed after
# they thought about them. drop_block leaves those old thoughts out instead (a resumed job, tools
# that changed, a history that was shortened).
ADAPTIVE = {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
BINDING_BETA = "thinking-binding-controls-2026-08-01"
# "Overloaded" (529) is no InternalServerError for the library, and an error in the middle of a streamed
# answer has no status code, only one of these names
BUSY = {"overloaded_error", "api_error", "timeout_error"}
LETTERS_PER_TOKEN = 4
STOP_REASONS = {"tool_calls": "tool_use", "stop": "end_turn", "length": "max_tokens",
                "content_filter": "refusal"}


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass
class Reply:
    content: list
    stop_reason: str
    model: str
    usage: Usage = field(default_factory=Usage)
    dollars: float | None = None

    @property
    def text(self) -> str:
        return "\n".join(block.text for block in self.content if block.type == "text").strip()

    @property
    def tool_calls(self) -> list:
        return [block for block in self.content if block.type == "tool_use"]


class LLMError(Exception):
    """kind: "offline" (no connection, a timeout or the service is down), "limit" (rate
    limited) or "other"."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class LLMUnavailable(LLMError):
    """Offline or rate limited: not the caller's fault, try again later."""


def claude_client(timeout: float = 60, retries: int = 2,
                  api_key: str | None = None) -> anthropic.AsyncAnthropic:
    """A Claude client a plugin keeps open and passes to complete() for each call."""
    return anthropic.AsyncAnthropic(api_key=api_key or env_var("ANTHROPIC_API_KEY"),
                                    timeout=timeout, max_retries=retries)


def key_problem(key: str) -> str | None:
    """Ask Claude's server whether the key works (listing models is free). None when it does,
    else one sentence for the user."""
    try:
        with anthropic.Anthropic(api_key=key, timeout=15, max_retries=1) as client:
            client.models.list(limit=1)
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        return "Claude rejected this key. Copy it again and paste all of it."
    except anthropic.APIConnectionError:
        return "Can't reach Claude to check the key. Check your internet and try again."
    except anthropic.APIError:
        return "Claude couldn't check the key right now. Try again in a minute."
    return None


async def complete(messages: list, *, system: str, model: str, max_tokens: int,
                   log_usage: Callable[..., None] | None = None, tools: list | None = None,
                   effort: str | None = None, thinking: dict | None = None,
                   fallbacks: bool = False, cache: bool = False, betas: list | None = None,
                   provider: dict | None = None, client=None, timeout: float = 60,
                   retries: int = 2, api_key: str | None = None,
                   on_event: Callable[[object], None] | None = None) -> Reply:
    """One call. provider: None for Claude, else a provider from the settings (its own model is
    used; effort, thinking, fallbacks and caching are Claude's and left out). client: an
    already open client to reuse (tests put a stand-in here). on_event: Claude's answer comes as a
    stream and this hears each piece. A long answer needs that: without a stream nothing arrives
    until all of it is written, and the time limit for a silent connection ends the call."""
    try:
        if provider:
            reply = await ask_other(messages, system, max_tokens, tools, provider, client,
                                    timeout, retries)
        else:
            reply = await ask_claude(messages, system, model, max_tokens, tools, effort, thinking,
                                     fallbacks, cache, betas, client, timeout, retries, api_key, on_event, log_usage)
    except (anthropic.APIConnectionError, openai.APIConnectionError,
            anthropic.InternalServerError, openai.InternalServerError, httpx2.TransportError, TimeoutError) as error:
        raise LLMUnavailable("offline", str(error) or type(error).__name__) from error
    except (anthropic.RateLimitError, openai.RateLimitError) as error:
        raise LLMUnavailable("limit", str(error)) from error
    except (anthropic.APIError, openai.APIError) as error:
        if getattr(error, "type", "") in BUSY or getattr(error, "status_code", 0) >= 500:
            raise LLMUnavailable("offline", str(error)) from error
        raise LLMError("other", str(error)) from error
    if log_usage:
        counts = reply.usage
        if provider:
            log_usage(reply.model, counts.input_tokens, counts.output_tokens,
                      counts.cache_read_input_tokens, 0, provider=provider["name"],
                      dollars=reply.dollars)
        else:
            log_usage(reply.model, counts.input_tokens, counts.output_tokens,
                      counts.cache_read_input_tokens, counts.cache_creation_input_tokens)
    return reply


async def ask_claude(messages, system, model, max_tokens, tools, effort, thinking, fallbacks,
                     cache, betas, client, timeout, retries, api_key=None, on_event=None, log_usage=None) -> Reply:
    request = {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages}
    betas = list(betas or []) + ([FALLBACK_BETA] if fallbacks else [])
    if model.startswith(("claude-opus", "claude-sonnet")):
        thinking = ADAPTIVE
        betas.append(BINDING_BETA)
    if tools:
        request["tools"] = tools
    if effort:
        request["output_config"] = {"effort": effort}
    if thinking:
        request["thinking"] = thinking
    if cache:
        request["cache_control"] = {"type": "ephemeral"}
    own = client is None
    if own:
        client = claude_client(timeout, retries, api_key)
    try:
        extra = {"fallbacks": "default"} if fallbacks else {}
        if on_event:
            async with client.beta.messages.stream(**request, betas=betas, **extra) as stream:
                try:
                    async for event in stream:
                        on_event(event)
                    response = await stream.get_final_message()
                except BaseException:  # also cancelled: what was written until then is on the bill
                    log_part(stream, log_usage)
                    raise
        elif betas:
            response = await client.beta.messages.create(**request, betas=betas, **extra)
        else:
            response = await client.messages.create(**request)
    finally:
        if own:
            await client.close()
    counts = response.usage
    usage = Usage(counts.input_tokens, counts.output_tokens,
                  getattr(counts, "cache_read_input_tokens", 0) or 0,
                  getattr(counts, "cache_creation_input_tokens", 0) or 0)
    dollars = cost(response.model, usage.input_tokens, usage.output_tokens,
                   usage.cache_read_input_tokens, usage.cache_creation_input_tokens)
    return Reply(list(response.content), response.stop_reason, response.model, usage, dollars)


def log_part(stream, log_usage: Callable[..., None] | None):
    """The tokens of an answer that broke off. Claude counts the written ones only at the end, so those are
    worked out from the letters that came."""
    try:
        begun = stream.current_message_snapshot
    except (AssertionError, AttributeError):  # nothing came at all
        return
    counts = begun.usage
    letters = sum(len(str(getattr(block, part, "") or "")) for block in begun.content for part in ("text", "thinking", "input"))
    if log_usage:
        log_usage(begun.model, counts.input_tokens, max(counts.output_tokens, letters // LETTERS_PER_TOKEN),
                  counts.cache_read_input_tokens or 0, counts.cache_creation_input_tokens or 0)


async def ask_other(messages, system, max_tokens, tools, provider, client, timeout,
                    retries) -> Reply:
    request = {"model": provider["model"], "max_tokens": max_tokens,
               "messages": to_openai(system, messages)}
    functions = [as_function(tool) for tool in tools or [] if "input_schema" in tool]
    if functions:
        request["tools"] = functions
    own = client is None
    if own:
        client = openai.AsyncOpenAI(api_key=providers.api_key(provider),
                                    base_url=provider["base_url"], timeout=timeout,
                                    max_retries=retries)
    try:
        try:
            response = await client.chat.completions.create(**request)
        except openai.BadRequestError as error:
            if "max_completion_tokens" not in str(error):  # OpenAI's newer models know only that name
                raise
            request["max_completion_tokens"] = request.pop("max_tokens")
            response = await client.chat.completions.create(**request)
    finally:
        if own:
            await client.close()
    if not getattr(response, "choices", None):
        raise LLMUnavailable("offline", "Provider returned an empty response.")
    choice = response.choices[0]
    content = []
    if choice.message.content:
        content.append(SimpleNamespace(type="text", text=choice.message.content))
    for call in choice.message.tool_calls or []:
        try:
            arguments = json.loads(call.function.arguments or "{}")
        except json.JSONDecodeError:
            arguments = {}
        content.append(SimpleNamespace(type="tool_use", id=call.id, name=call.function.name,
                                       input=arguments))
    counts = response.usage
    prompt, reply = (counts.prompt_tokens or 0, counts.completion_tokens or 0) if counts else (0, 0)
    details = getattr(counts, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", 0) or 0
    usage = Usage(max(0, prompt - cached), reply, cached)
    stop = STOP_REASONS.get(choice.finish_reason, choice.finish_reason or "end_turn")
    return Reply(content, stop, provider["model"], usage, providers.dollars(provider, prompt, reply))


def as_function(tool: dict) -> dict:
    """A Claude tool definition as an OpenAI function."""
    return {"type": "function", "function": {
        "name": tool["name"], "description": tool.get("description", ""),
        "parameters": tool["input_schema"]}}


def as_dict(block) -> dict:
    if isinstance(block, dict):
        return block
    if hasattr(block, "model_dump"):
        return block.model_dump()
    return vars(block)


def result_text(content) -> str:
    """A tool result's content as plain text; pictures are left out (with a note)."""
    if isinstance(content, str):
        return content
    parts = []
    for block in map(as_dict, content or []):
        parts.append(block.get("text", "") if block.get("type") == "text" else "[picture left out]")
    return "\n".join(parts)


def to_openai(system: str, messages: list) -> list[dict]:
    """Claude-style messages as OpenAI chat messages. Blocks other than text, tool calls and
    tool results (pictures, server tool results) are left out."""
    converted = [{"role": "system", "content": system}] if system else []
    for message in messages:
        content = message["content"]
        if isinstance(content, str):
            converted.append({"role": message["role"], "content": content})
            continue
        texts, calls, results = [], [], []
        for block in map(as_dict, content):
            if block.get("type") == "text":
                texts.append(block["text"])
            elif block.get("type") == "tool_use":
                calls.append({"id": block["id"], "type": "function", "function": {
                    "name": block["name"], "arguments": json.dumps(block["input"])}})
            elif block.get("type") == "tool_result":
                results.append({"role": "tool", "tool_call_id": block["tool_use_id"],
                                "content": result_text(block.get("content"))})
        if message["role"] == "assistant":
            converted.append({"role": "assistant", "content": "\n".join(texts) or None}
                             | ({"tool_calls": calls} if calls else {}))
        else:
            converted.extend(results)
            if texts:
                converted.append({"role": "user", "content": "\n".join(texts)})
    return converted
