"""Tongji chat transport and goal parsing. The caller owns authorization and accounting."""

import json
import re
from collections.abc import Callable
from contextlib import closing, suppress
from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection
from socket import SHUT_RDWR, socket
from threading import Event, Timer
from time import monotonic
from unicodedata import normalize

from pydantic import BaseModel

from app.config import MAX_CALL_TOKENS, GoalProvider
from app.goal_candidate import GoalCandidate, GoalInput
from app.service_templates import prompt

_FRAMING_TOKENS = 256
_MAX_BYTES = 32 * 1024
_TIMEOUT = 15
# No resource, topic or task references are supplied to this template.
_REFERENCE = re.compile(
    r"//|www\.|(?:https?|ftp|file|data|javascript|mailto):|"
    r"[a-z0-9-]+\.(?:com|net|org|cn|io|edu|gov|dev|ai|app|xyz|test|invalid)(?![a-z])|"
    r"\[[^\]]*\](?:\(|\[)|\[[a-z]*\d+\]|(?:topic|task|resource|item|goal)_?(?:id|ref)\b|"
    r"(?:\bref|引用|来源)\s*[:=]|"
    r"(?<![a-z0-9])(?:py\.[a-z][\w.-]*|[krt]\d+)(?![a-z0-9])|[\x00-\x08\x0b\x0c\x0e-\x1f]",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Parsed:
    candidate: GoalCandidate
    input_tokens: int | None
    output_tokens: int | None
    response_model: str | None = None
    reasoning_tokens: int | None = None
    reasoning_present: bool | None = None


class ProviderFailure(Exception):
    def __init__(
        self,
        code: str,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        *,
        output_limited: bool = False,
    ):
        super().__init__(code)
        self.code = code
        # Preserve the existing failure category for callers and settlement.
        self.record_code = "AI_OUTPUT_LIMIT" if output_limited else code
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


def validate_candidate(value: object) -> GoalCandidate:
    from app.model_access import private

    if isinstance(value, GoalCandidate):
        value = dict(value)
    try:
        candidate = GoalCandidate.model_validate(value, strict=True)
    except ValueError:
        pass
    else:
        fields = [candidate.title, candidate.criteria or "", *candidate.missing]
        if len(candidate.missing) <= 3 and not any(
            private(field) or _REFERENCE.search(normalize("NFKC", field)) for field in fields
        ):
            return candidate
    # Do not attach a validation exception containing the raw model output.
    raise ProviderFailure("AI_INVALID_OUTPUT")


def request_body(prompt: str, data: dict, config: GoalProvider) -> bytes:
    request = {
        "model": config.model,
        "stream": False,
        "response_format": {"type": "json_object"},
        "max_tokens": config.max_output_tokens,
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
        ],
    }
    # This template option belongs to Qwen. Other deployments use the common JSON contract.
    if config.model == "Qwen4-35B-A3B":
        request["chat_template_kwargs"] = {"reasoning_effort": "off"}
    body = json.dumps(request, ensure_ascii=False).encode("utf-8")
    # The caller reserves input and output together. A shorter decimal field
    # can only reduce this estimate. The shared budget check rejects input
    # that leaves no room for even one token.
    available = MAX_CALL_TOKENS - len(body) - _FRAMING_TOKENS
    if config.max_output_tokens > available:
        request["max_tokens"] = max(1, available)
        body = json.dumps(request, ensure_ascii=False).encode("utf-8")
    return body


def reserve_bytes(body: bytes) -> int:
    # Count the complete UTF-8 request plus headroom for provider message framing.
    return len(body) + _FRAMING_TOKENS + json.loads(body)["max_tokens"]


def _body(draft: GoalInput, config: GoalProvider, version: str | None = None) -> bytes:
    data = draft.model_dump(include={"description", "direction"}, exclude_none=True)
    return request_body(prompt("goal_parse", version), data, config)


def reservation(draft: GoalInput, config: GoalProvider, version: str | None = None) -> int:
    return reserve_bytes(_body(draft, config, version))


def _connect(host: str, deadline: float) -> tuple[HTTPSConnection, socket, float]:
    # Only failures before request() are known to precede the POST.
    connection = None
    try:
        connection = HTTPSConnection(host, timeout=5)
        connection.set_debuglevel(0)
        connection.connect()
        sock = connection.sock
        remaining = deadline - monotonic()
        if sock is not None and remaining > 0:
            sock.settimeout(remaining)
            return connection, sock, remaining
    except (OSError, HTTPException, ValueError):
        pass
    if connection is not None:
        with suppress(OSError):
            connection.close()
    raise ProviderFailure("AI_NOT_SENT")


def _post(
    body: bytes,
    secret: str,
    config: GoalProvider,
    *,
    before_post: Callable[[], None] | None = None,
) -> bytes:
    if not isinstance(secret, str) or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", secret):
        raise ProviderFailure("AI_NOT_SENT")
    headers = {"Authorization": f"Bearer {secret}", "Content-Type": "application/json"}
    deadline = monotonic() + _TIMEOUT
    connection, sock, remaining = _connect(config.host, deadline)
    expired = Event()

    def interrupt() -> None:
        # Publish the cause before waking the reader, even on a coarse clock.
        expired.set()
        with suppress(OSError):
            sock.shutdown(SHUT_RDWR)

    def timed_out() -> bool:
        return expired.is_set() or monotonic() >= deadline

    # Keep the same deadline through authorization, headers and the complete body.
    timer = Timer(remaining, interrupt)
    try:
        timer.start()
        if before_post is not None:
            # Business exceptions must reach the caller unchanged, even on timeout.
            before_post()
            if timed_out():
                raise ProviderFailure("AI_NOT_SENT")

        # HTTPSConnection never follows redirects or retries a paid request.
        try:
            connection.request("POST", config.path, body, headers)
            with closing(connection.getresponse()) as response:
                if response.status in (408, 504):
                    raise TimeoutError
                if response.status != 200:
                    raise HTTPException
                payload = response.read(_MAX_BYTES + 1)
                declared = response.getheader("Content-Length")
            expected = int(declared) if isinstance(declared, str) else len(payload)
        except TimeoutError:
            code = "AI_TIMEOUT"
        except (OSError, HTTPException):
            code = "AI_UNAVAILABLE"
        except ValueError:
            code = "AI_INVALID_OUTPUT"
        else:
            if timed_out():
                raise ProviderFailure("AI_TIMEOUT")
            if len(payload) > _MAX_BYTES or expected < len(payload):
                raise ProviderFailure("AI_INVALID_OUTPUT")
            # HTTPResponse.read(limit) can silently return a short body on disconnect.
            if len(payload) < expected:
                raise ProviderFailure("AI_UNAVAILABLE")
            return payload
        raise ProviderFailure("AI_TIMEOUT" if timed_out() else code)
    finally:
        timer.cancel()
        if timer.ident is not None:
            timer.join()
        with suppress(OSError, HTTPException):
            connection.close()


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ProviderFailure("AI_INVALID_OUTPUT")
    return result


def _json_object(text: str) -> dict[str, object]:
    def reject_constant(_: str) -> None:
        raise ValueError

    value = json.loads(text, object_pairs_hook=_unique_object, parse_constant=reject_constant)
    if not isinstance(value, dict):
        raise ProviderFailure("AI_INVALID_OUTPUT")
    return value


def _candidate(
    data: dict[str, object], validate: Callable[[object], BaseModel] = validate_candidate
) -> tuple[BaseModel, bool]:
    match data:
        case {
            "choices": [
                {"finish_reason": "stop", "message": {"content": str() as content} as message}
            ]
        }:
            if message.get("role", "assistant") != "assistant" or any(
                message.get(key) for key in ("tool_calls", "function_call", "refusal")
            ):
                raise ProviderFailure("AI_INVALID_OUTPUT")
        case _:
            raise ProviderFailure("AI_INVALID_OUTPUT")
    reasoning_present = any(
        isinstance(value, str) and value.strip()
        for value in (message.get("reasoning_content"), message.get("reasoning"))
    )
    return validate(_json_object(content)), reasoning_present


def _usage(usage: dict[str, object]) -> tuple[int | None, int | None]:
    pair = None
    for left, right in (("prompt_tokens", "completion_tokens"), ("input_tokens", "output_tokens")):
        if left not in usage and right not in usage:
            continue
        sent, received = usage.get(left), usage.get(right)
        if type(sent) is not int or type(received) is not int or min(sent, received) < 0:
            return None, None
        total = usage.get("total_tokens", sent + received)
        if type(total) is not int or total != sent + received or total >= 2**63:
            return None, None
        if pair is not None and pair != (sent, received):
            return None, None
        pair = sent, received
    return pair or (None, None)


def _reasoning_tokens(usage: dict[str, object]) -> int | None:
    # Observation only. The completion/output count already includes these tokens.
    count = None
    sources = (usage.get("completion_tokens_details"), usage.get("output_tokens_details"), usage)
    for details in sources:
        if not isinstance(details, dict) or "reasoning_tokens" not in details:
            continue
        value = details["reasoning_tokens"]
        if type(value) is not int or not 0 <= value < 2**63 or count not in (None, value):
            return None
        count = value
    for output in (usage.get("completion_tokens"), usage.get("output_tokens")):
        if type(output) is int and count is not None and count > output:
            return None
    return count


def decode_response[R](
    payload: bytes, secret: str, validate: Callable[[object], BaseModel], result: Callable[..., R]
) -> R:
    try:
        data = _json_object(payload.decode("utf-8"))
    except (ValueError, RecursionError):
        # No usable envelope or usage. Discard the decoder exception and its input.
        data = {}
    usage = data.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    sent, received = _usage(usage)
    # Only the provider's explicit, single-choice stop reason establishes truncation.
    # Neither a full token count nor malformed JSON is sufficient evidence.
    match data.get("choices"):
        case [{"finish_reason": "length"}]:
            raise ProviderFailure("AI_INVALID_OUTPUT", sent, received, output_limited=True)
    model = data.get("model")
    if not (
        isinstance(model, str)
        and len(model) <= 96
        and secret not in model
        and all(
            re.fullmatch(r"(?!sk[-_])[a-z0-9][a-z0-9._-]*", part, re.ASCII | re.IGNORECASE)
            for part in model.split("/", 1)
        )
    ):
        model = None
    try:
        candidate, reasoning_present = _candidate(data, validate)
        # Nested journal activities and directory entries must also be checked after decoding.
        if secret in candidate.model_dump_json():
            raise ProviderFailure("AI_INVALID_OUTPUT")
    except (ProviderFailure, ValueError, RecursionError):
        pass
    else:
        return result(
            candidate,
            sent,
            received,
            response_model=model,
            reasoning_tokens=_reasoning_tokens(usage),
            reasoning_present=reasoning_present,
        )
    # Preserve known usage without retaining an exception carrying the response text.
    raise ProviderFailure("AI_INVALID_OUTPUT", sent, received)


def _decode(payload: bytes, secret: str) -> Parsed:
    return decode_response(payload, secret, validate_candidate, Parsed)


def parse_goal(
    draft: GoalInput,
    secret: str,
    config: GoalProvider,
    *,
    before_post: Callable[[], None] | None = None,
) -> Parsed:
    payload = _post(_body(draft, config), secret, config, before_post=before_post)
    return _decode(payload, secret)
