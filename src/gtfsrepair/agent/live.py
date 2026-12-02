"""The live caller: the Anthropic SDK with its own retries off."""

from __future__ import annotations

from typing import Any

import anthropic

from gtfsrepair.http.client import CONNECT_S, TIMEOUT_S

TIMEOUT = anthropic.Timeout(TIMEOUT_S, connect=CONNECT_S)


class LiveCaller:
    """The Anthropic SDK with its own retries off. The SDK alone reads the key."""

    def __init__(self, timeout: float | anthropic.Timeout = TIMEOUT) -> None:
        self.client = anthropic.Anthropic(max_retries=0, timeout=timeout)

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        """Make one attempt."""
        message = self.client.messages.create(**request)
        return {
            "content": [block.model_dump(mode="json") for block in message.content],
            "stop_reason": message.stop_reason,
            "model": message.model,
            "usage": [message.usage.input_tokens, message.usage.output_tokens],
            "request_id": message._request_id or "",
        }
