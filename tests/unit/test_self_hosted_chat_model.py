"""A self-hosted model gets a system message only at the start of each request.

The servers behind the self-hosted provider render each request with the served model's chat
template, and Qwen3.8's template rejects a system message anywhere but first.
"""

import json
from enum import StrEnum
from typing import NamedTuple, cast

import httpx2
import pytest
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from glossogen.llm import pydantic_ai_model_factory
from glossogen.llm.pydantic_ai_model_factory import (
    AGENT_ID_HEADER,
    RETURN_TOKEN_IDS_OPTION,
    RUN_ID_HEADER,
    agent_model_settings,
    build_pydantic_ai_model,
)
from glossogen.llm.self_hosted_chat_model import (
    PROMPT_TOKEN_IDS_DETAIL,
    PYDANTIC_AI_LOGPROBS_DETAIL,
    TOKEN_IDS_DETAIL,
    TOKEN_LOGPROBS_DETAIL,
    SelfHostedChatModel,
    TokenLogprobsMismatch,
)
from glossogen.model_catalog.provider_catalog import (
    SELF_HOSTED_API_KEY_VAR,
    SELF_HOSTED_BASE_URLS_VAR,
    Provider,
)
from glossogen.models.agent_model_settings import AgentModelSettings

MODEL = "qwen-under-test"
BASE_URL = "http://vllm.test/v1"
API_KEY = "test-key"
SYSTEM_PROMPT = "You are player_b."


class ToolCallReply(NamedTuple):
    """A scripted reply that calls one tool."""

    tool_name: str
    arguments: str


class SentMessage(BaseModel):
    """One chat message of a request that the server received."""

    role: str
    content: str | None


class SentRequest(BaseModel):
    """The messages of a chat completion request that the server received."""

    messages: list[SentMessage]


class ScriptedChatServer:
    """An OpenAI-compatible chat endpoint that answers each request with the next scripted reply.

    A ``str`` reply is the assistant's text, and ``""`` is an empty response.
    """

    def __init__(self, replies: list[str | ToolCallReply]) -> None:
        self.replies = replies
        self.requests: list[SentRequest] = []
        self.bodies: list[str] = []
        self.headers: list[httpx2.Headers] = []

    def respond(self, request: httpx2.Request) -> httpx2.Response:
        """Keep the request and answer with the next reply."""
        self.headers.append(request.headers)
        self.bodies.append(request.content.decode())
        self.requests.append(SentRequest.model_validate_json(json_data=request.content))
        reply = self.replies[len(self.requests) - 1]
        message: dict[str, object] = {"role": "assistant", "content": reply}
        finish_reason = "stop"
        if isinstance(reply, ToolCallReply):
            call = {"name": reply.tool_name, "arguments": reply.arguments}
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": f"call-{len(self.requests)}", "type": "function", "function": call}
                ],
            }
            finish_reason = "tool_calls"
        return httpx2.Response(
            status_code=200,
            json={
                "id": f"chatcmpl-{len(self.requests)}",
                "object": "chat.completion",
                "created": 0,
                "model": MODEL,
                "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
            },
        )

    def client(self) -> httpx2.AsyncClient:
        """An HTTP client whose requests this server answers."""
        return httpx2.AsyncClient(transport=httpx2.MockTransport(handler=self.respond))


def serve_self_hosted_model(
    replies: list[str | ToolCallReply], monkeypatch: pytest.MonkeyPatch
) -> ScriptedChatServer:
    """Point the self-hosted provider's model at a scripted server that answers with ``replies``."""
    server = ScriptedChatServer(replies=replies)
    monkeypatch.setenv(name=SELF_HOSTED_BASE_URLS_VAR, value=json.dumps(obj={MODEL: BASE_URL}))
    monkeypatch.setenv(name=SELF_HOSTED_API_KEY_VAR, value=API_KEY)
    monkeypatch.setattr(
        target=pydantic_ai_model_factory,
        name="redirect_following_http_client",
        value=server.client,
    )
    return server


def move(direction: str) -> str:
    """Move the figure one square."""
    return f"You moved {direction}."


def agent_on(model: OpenAIChatModel | str) -> Agent[None, str]:
    """An agent with the ``move`` tool."""
    return Agent(model=model, system_prompt=SYSTEM_PROMPT, tools=[move])


def self_hosted_agent() -> Agent[None, str]:
    return agent_on(
        model=build_pydantic_ai_model(
            model=MODEL, provider=Provider.SELF_HOSTED, self_hosted_strict_tools=True
        )
    )


async def test_feedback_after_an_empty_response_goes_out_as_a_user_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """pydantic-ai answers an empty response with feedback that asks for output.

    Sent as a system message after the first, Qwen3.8's chat template refused it, and vLLM
    answered HTTP 400 to every retry of the request.
    """
    server = serve_self_hosted_model(replies=["", "Done."], monkeypatch=monkeypatch)

    await self_hosted_agent().run(user_prompt="Your move.")

    retry = server.requests[1]
    assert [message.role for message in retry.messages] == ["system", "user", "user"]


async def test_feedback_after_a_tool_result_is_not_a_system_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In the runs that failed, the empty response came right after a tool result."""
    replies: list[str | ToolCallReply] = [
        ToolCallReply(tool_name="move", arguments='{"direction": "down"}'),
        "",
        "Done.",
    ]
    server = serve_self_hosted_model(replies=replies, monkeypatch=monkeypatch)

    await self_hosted_agent().run(user_prompt="Your move.")

    retry = server.requests[2]
    assert retry.messages[-2].role == "tool"
    assert "system" not in [message.role for message in retry.messages[1:]]


async def test_the_only_system_message_is_the_agents_prompt_as_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unless the model class turns it off, pydantic-ai adds a sentence about its ``<system>``
    tag to the start of every request."""
    server = serve_self_hosted_model(replies=["Done."], monkeypatch=monkeypatch)

    await self_hosted_agent().run(user_prompt="Your move.")

    sent = server.requests[0].messages
    system_messages = [message for message in sent if message.role == "system"]
    assert system_messages == [SentMessage(role="system", content=SYSTEM_PROMPT)]


async def test_a_run_without_an_empty_response_sends_what_openai_chat_model_sends() -> None:
    """Both models get a tool call, then text, and send the same request bodies."""
    replies: list[str | ToolCallReply] = [
        ToolCallReply(tool_name="move", arguments='{"direction": "down"}'),
        "Done.",
    ]
    servers = [ScriptedChatServer(replies=replies), ScriptedChatServer(replies=replies)]
    plain = OpenAIChatModel(
        model_name=MODEL,
        provider=OpenAIProvider(
            base_url=BASE_URL, api_key=API_KEY, http_client=servers[0].client()
        ),
    )
    self_hosted = SelfHostedChatModel(
        model_name=MODEL,
        provider=OpenAIProvider(
            base_url=BASE_URL, api_key=API_KEY, http_client=servers[1].client()
        ),
        strict_tools=True,
    )

    await agent_on(model=plain).run(user_prompt="Your move.")
    await agent_on(model=self_hosted).run(user_prompt="Your move.")

    assert len(servers[1].bodies) == 2
    assert [json.loads(s=body) for body in servers[1].bodies] == [
        json.loads(s=body) for body in servers[0].bodies
    ]


def sent_tools(body: str) -> list[dict[str, object]]:
    """The ``function`` entry of each tool in a request body."""
    tools = cast(list[dict[str, dict[str, object]]], json.loads(s=body)["tools"])
    return [tool["function"] for tool in tools]


@pytest.mark.parametrize("strict_tools", [True, False])
async def test_strict_tools_off_sends_the_same_tool_without_the_strict_key(
    strict_tools: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """vLLM applies a grammar to a strict tool's calls, which forces tokens the model may not
    choose."""
    server = serve_self_hosted_model(replies=["Done."], monkeypatch=monkeypatch)
    model = build_pydantic_ai_model(
        model=MODEL, provider=Provider.SELF_HOSTED, self_hosted_strict_tools=strict_tools
    )

    await agent_on(model=model).run(user_prompt="Your move.")

    [function] = sent_tools(body=server.bodies[0])
    expected_strict: bool | None = None
    if strict_tools:
        expected_strict = True
    assert function.get("strict") is expected_strict
    assert function["name"] == "move"
    assert function["parameters"] == {
        "additionalProperties": False,
        "properties": {"direction": {"type": "string"}},
        "required": ["direction"],
        "type": "object",
    }


async def test_each_request_of_a_self_hosted_agent_carries_the_run_and_agent_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The headers come from the agent's settings and reach the server on every request."""
    replies: list[str | ToolCallReply] = [
        ToolCallReply(tool_name="move", arguments='{"direction": "down"}'),
        "Done.",
    ]
    server = serve_self_hosted_model(replies=replies, monkeypatch=monkeypatch)
    agent = Agent(
        model=build_pydantic_ai_model(
            model=MODEL, provider=Provider.SELF_HOSTED, self_hosted_strict_tools=True
        ),
        system_prompt=SYSTEM_PROMPT,
        tools=[move],
        model_settings=agent_model_settings(
            provider=Provider.SELF_HOSTED,
            model=MODEL,
            settings=AgentModelSettings(),
            run_id="signal_game/1795184024",
            agent_id="player_b",
            record_token_ids=False,
        ),
    )

    await agent.run(user_prompt="Your move.")

    sent = [(each[RUN_ID_HEADER], each[AGENT_ID_HEADER]) for each in server.headers]
    assert sent == [("signal_game/1795184024", "player_b")] * 2


def logprob_entries(values: list[float]) -> dict[str, object]:
    """A choice's ``logprobs`` as the OpenAI API returns them, one entry per answer token."""
    return {
        "content": [
            {"token": f"t{index}", "logprob": value, "bytes": [116], "top_logprobs": []}
            for index, value in enumerate(values)
        ]
    }


PROMPT_IDS = [11, 12, 13]


class TokenIdLayout(StrEnum):
    """Where a server puts the token ids in a chat completion."""

    VLLM = "vllm"
    SGLANG = "sglang"


def response_body(
    layout: TokenIdLayout, token_ids: list[int], logprobs: dict[str, object] | None
) -> dict[str, object]:
    """A chat completion that holds ``PROMPT_IDS`` and ``token_ids`` where ``layout`` puts them.

    vLLM puts the prompt's ids on the response and the answer's on the choice, as ``token_ids``.
    SGLang puts both on the choice, the answer's as ``response_token_ids``.
    """
    choice: dict[str, object] = {
        "index": 0,
        "message": {"role": "assistant", "content": "Done."},
        "finish_reason": "stop",
    }
    if logprobs is not None:
        choice["logprobs"] = logprobs
    body: dict[str, object] = {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 0,
        "model": MODEL,
        "choices": [choice],
    }
    if layout is TokenIdLayout.VLLM:
        body["prompt_token_ids"] = PROMPT_IDS
        choice["token_ids"] = token_ids
    else:
        choice["prompt_token_ids"] = PROMPT_IDS
        choice["response_token_ids"] = token_ids
    return body


async def run_with_token_ids(
    sent: list[dict[str, object]],
    layout: TokenIdLayout,
    token_ids: list[int],
    logprobs: dict[str, object] | None,
) -> ModelResponse:
    """Run one turn against a server that returns ``token_ids`` in ``layout`` and, unless None,
    ``logprobs``."""

    def respond(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(s=request.content))
        body = response_body(layout=layout, token_ids=token_ids, logprobs=logprobs)
        # Written by hand because httpx refuses NaN, which a server other than vLLM can send.
        return httpx2.Response(
            status_code=200,
            content=json.dumps(obj=body, allow_nan=True).encode(),
            headers={"content-type": "application/json"},
        )

    model = SelfHostedChatModel(
        model_name=MODEL,
        provider=OpenAIProvider(
            base_url=BASE_URL,
            api_key=API_KEY,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler=respond)),
        ),
        strict_tools=True,
    )
    agent = Agent(
        model=model,
        system_prompt=SYSTEM_PROMPT,
        model_settings=agent_model_settings(
            provider=Provider.SELF_HOSTED,
            model=MODEL,
            settings=AgentModelSettings(),
            run_id="signal_game/1795184024",
            agent_id="player_a",
            record_token_ids=True,
        ),
    )
    result = await agent.run(user_prompt="Your move.")
    response = result.all_messages()[-1]
    assert isinstance(response, ModelResponse)
    return response


@pytest.mark.parametrize("layout", list(TokenIdLayout))
async def test_a_response_keeps_the_token_ids_and_logprobs_that_the_server_returned(
    layout: TokenIdLayout,
) -> None:
    """With the knob on, the request asks the server for token ids and logprobs, and the response
    keeps the ids and one logprob per answer token, without pydantic-ai's per-token text and
    bytes."""
    sent: list[dict[str, object]] = []

    response = await run_with_token_ids(
        sent=sent,
        layout=layout,
        token_ids=[21, 22],
        logprobs=logprob_entries(values=[-0.5, -1.25]),
    )

    assert sent[0][RETURN_TOKEN_IDS_OPTION] is True
    assert sent[0]["logprobs"] is True
    assert response.provider_details is not None
    assert response.provider_details[PROMPT_TOKEN_IDS_DETAIL] == PROMPT_IDS
    assert response.provider_details[TOKEN_IDS_DETAIL] == [21, 22]
    assert response.provider_details[TOKEN_LOGPROBS_DETAIL] == [-0.5, -1.25]
    assert PYDANTIC_AI_LOGPROBS_DETAIL not in response.provider_details


@pytest.mark.parametrize(
    "logprobs",
    [
        None,
        logprob_entries(values=[-0.5]),
        logprob_entries(values=[-0.5, -0.5, -0.5]),
        logprob_entries(values=[-0.5, -9999.0]),
        logprob_entries(values=[-0.5, float("nan")]),
    ],
    ids=[
        "no logprobs",
        "one logprob for two token ids",
        "three logprobs for two token ids",
        "vLLM's value for a missing logprob",
        "a logprob that is not a number",
    ],
)
@pytest.mark.parametrize("layout", list(TokenIdLayout))
async def test_token_ids_without_one_logprob_per_answer_token_fail_the_request(
    logprobs: dict[str, object] | None, layout: TokenIdLayout
) -> None:
    with pytest.raises(TokenLogprobsMismatch):
        await run_with_token_ids(sent=[], layout=layout, token_ids=[21, 22], logprobs=logprobs)


async def test_an_answer_without_tokens_needs_no_logprobs() -> None:
    response = await run_with_token_ids(
        sent=[], layout=TokenIdLayout.VLLM, token_ids=[], logprobs=None
    )

    assert response.provider_details is not None
    assert response.provider_details[TOKEN_IDS_DETAIL] == []
    assert response.provider_details[TOKEN_LOGPROBS_DETAIL] == []


class RedirectingChatServer:
    """A chat endpoint that answers the request with a 303, as a Modal web endpoint does after
    150 seconds, and answers the redirected GET with the completion."""

    def __init__(self) -> None:
        self.methods: list[str] = []

    def respond(self, request: httpx2.Request) -> httpx2.Response:
        """Redirect the POST, and answer the GET that follows it."""
        self.methods.append(request.method)
        if request.method == "POST":
            return httpx2.Response(status_code=303, headers={"location": f"{BASE_URL}/result"})
        message = {"role": "assistant", "content": "Done."}
        return httpx2.Response(
            status_code=200,
            json={
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "created": 0,
                "model": MODEL,
                "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
            },
        )

    def client(self) -> httpx2.AsyncClient:
        """An HTTP client whose requests this server answers."""
        return httpx2.AsyncClient(transport=httpx2.MockTransport(handler=self.respond))


async def test_a_redirected_request_gets_its_answer_from_the_redirect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The model's client follows the 303 to the result instead of failing and sending the
    request a second time."""
    server = RedirectingChatServer()
    monkeypatch.setenv(name=SELF_HOSTED_BASE_URLS_VAR, value=json.dumps(obj={MODEL: BASE_URL}))
    monkeypatch.setenv(name=SELF_HOSTED_API_KEY_VAR, value=API_KEY)
    monkeypatch.setattr(
        target=pydantic_ai_model_factory, name="create_async_httpx2_client", value=server.client
    )

    result = await self_hosted_agent().run(user_prompt="Your move.")

    assert result.output == "Done."
    assert server.methods == ["POST", "GET"]
