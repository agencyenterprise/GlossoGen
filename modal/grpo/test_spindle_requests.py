"""What a player's requests send to a Spindle server under the GLM game config, and what the
player keeps from the answers, against a scripted server.

A self-hosted player, built with the agent settings of ``signal_game_shapes_glm.json`` and
``record_token_ids`` on, plays two turns. The scripted server answers as SGLang does with GLM's
reasoning and tool-call parsers on: the first answer holds ``reasoning_content`` and a tool
call, the second text. Each answer carries the token ids on the choice (``prompt_token_ids`` and
``response_token_ids``) and one logprob per answer token. Run from the repository root:

    VIRTUAL_ENV= uv run --no-sync pytest modal/grpo/test_spindle_requests.py
"""

import json
from pathlib import Path
from typing import Any, NamedTuple

import httpx2
from loop_fakes import SPINDLE_MODEL
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse
from pydantic_ai.providers.openai import OpenAIProvider

from glossogen.llm.pydantic_ai_model_factory import agent_model_settings
from glossogen.llm.self_hosted_chat_model import (
    PROMPT_TOKEN_IDS_DETAIL,
    TOKEN_IDS_DETAIL,
    TOKEN_LOGPROBS_DETAIL,
    SelfHostedChatModel,
)
from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import AgentModelSettings

HERE = Path(__file__).resolve().parent
SPINDLE_CHAT_FIELDS = frozenset(
    {
        "model", "temperature", "top_p", "top_k", "seed", "stop", "stream", "stream_options",
        "messages", "max_completion_tokens", "max_tokens", "reasoning_effort",
        "separate_reasoning", "tools", "tool_choice", "parallel_tool_calls", "logprobs",
        "top_logprobs", "return_token_ids", "return_prompt_token_ids",
    }
)  # fmt: skip
"""The request fields that Spindle's OpenAI chat route passes on; it drops every other field.
Copied from ``_COMMON_FIELDS`` and the ``chat/completions`` fields of Spindle's
``control_plane/openai_compat.py``."""
REASONING = "Partner moved left twice; I go to the blue star."
LOGPROB = -0.5


class TwoTurns(NamedTuple):
    """The bodies that the player sent, and the first answer that it kept."""

    bodies: list[dict[str, Any]]
    first: ModelResponse


def sglang_answer(*, turn: int) -> dict[str, Any]:
    """The scripted server's answer to its ``turn``-th request, shaped as SGLang returns it."""
    message: dict[str, Any] = {"role": "assistant", "content": "Done."}
    finish_reason = "stop"
    if turn == 1:
        message = {
            "role": "assistant",
            "content": None,
            "reasoning_content": REASONING,
            "tool_calls": [
                {
                    "id": "call-1",
                    "type": "function",
                    "function": {"name": "move", "arguments": '{"direction": "down"}'},
                }
            ],
        }
        finish_reason = "tool_calls"
    answer_ids = [100 + turn, 200 + turn, 300 + turn]
    logprobs = [
        {"token": "t", "logprob": LOGPROB, "bytes": [116], "top_logprobs": []} for _ in answer_ids
    ]
    choice = {
        "index": 0,
        "message": message,
        "finish_reason": finish_reason,
        "logprobs": {"content": logprobs},
        "prompt_token_ids": [1, 2, 3],
        "response_token_ids": answer_ids,
    }
    return {
        "id": f"c{turn}",
        "object": "chat.completion",
        "created": 0,
        "model": SPINDLE_MODEL,
        "choices": [choice],
    }


def move(direction: str) -> str:
    """Move the figure one square."""
    return f"You moved {direction}."


async def two_turns() -> TwoTurns:
    """Play two turns of a GLM player against the scripted server."""
    bodies: list[dict[str, Any]] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(status_code=200, json=sglang_answer(turn=len(bodies)))

    provider = OpenAIProvider(
        base_url="http://spindle.test/oai/api/v1",
        api_key="key",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler=respond)),
    )
    config = json.loads((HERE / "signal_game_shapes_glm.json").read_text())
    agent = Agent(
        model=SelfHostedChatModel(
            model_name=SPINDLE_MODEL,
            provider=provider,
            strict_tools=config["self_hosted_strict_tools"],
        ),
        system_prompt="You are player_a.",
        tools=[move],
        model_settings=agent_model_settings(
            provider=Provider.SELF_HOSTED,
            model=SPINDLE_MODEL,
            settings=AgentModelSettings.model_validate(config["agent_model_settings"]),
            run_id="signal_game/1",
            agent_id="player_a",
            record_token_ids=config["record_token_ids"],
        ),
    )
    result = await agent.run(user_prompt="Your move.")
    first = next(message for message in result.all_messages() if isinstance(message, ModelResponse))
    return TwoTurns(bodies=bodies, first=first)


async def test_spindle_keeps_every_field_that_the_glm_config_sends() -> None:
    played = await two_turns()

    assert len(played.bodies) == 2
    for body in played.bodies:
        assert set(body) <= SPINDLE_CHAT_FIELDS
        assert (body["temperature"], body["top_p"], body["top_k"]) == (1.0, 1.0, -1)
        assert body["reasoning_effort"] == "high"
        assert body["logprobs"] is True
        assert body["return_token_ids"] is True


async def test_the_second_request_sends_the_first_answers_reasoning_back() -> None:
    played = await two_turns()

    sent_back = [
        message for message in played.bodies[1]["messages"] if message["role"] == "assistant"
    ]
    assert [message.get("reasoning_content") for message in sent_back] == [REASONING]


async def test_the_player_keeps_sglangs_token_ids_and_logprobs() -> None:
    played = await two_turns()

    details = played.first.provider_details
    assert details is not None
    assert details[PROMPT_TOKEN_IDS_DETAIL] == [1, 2, 3]
    assert details[TOKEN_IDS_DETAIL] == [101, 201, 301]
    assert details[TOKEN_LOGPROBS_DETAIL] == [LOGPROB] * 3
