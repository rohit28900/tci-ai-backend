import asyncio
import json

import httpx

from app.core.config import Settings
from app.storage.chat import ChatProvider


def test_tokenizer_trims_history_then_sources_and_rejects_removed_citations():
    requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        prompt = json.loads(body["messages"][1]["content"])
        requests.append((request.url.path, prompt))
        if request.url.path == "/tokenize":
            over = prompt["prior_questions"] or len(prompt["sources"]) > 1
            return httpx.Response(200, json={"count": 3000 if over else 500})
        assert body["max_tokens"] == 700
        assert len(prompt["sources"]) == 1
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"answer":"text","sources":[2]}'}}]})

    async def run():
        settings = Settings(
            database_url="postgresql+psycopg://tci:local@localhost/tci",
            chat_base_url="http://model.invalid/v1", chat_model="test",
            chat_context_window=2048, chat_use_vllm_tokenizer=True,
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            provider = ChatProvider(settings, client)
            answer = await provider.answer("question", ["top source", "second source"], history=["older", "recent"], summary="previous topic")
        assert answer.sources == []
        assert requests[0][1]["older_topics"] == "previous topic"
        assert requests[1][1]["older_topics"] == ""
        assert [item[1]["prior_questions"] for item in requests[1:4]] == [["older", "recent"], ["recent"], []]
        assert requests[-1][0] == "/v1/chat/completions"

    asyncio.run(run())


def test_answer_abstains_when_no_source_fits():
    async def run():
        settings = Settings(
            database_url="postgresql+psycopg://tci:local@localhost/tci",
            chat_base_url="http://model.invalid/v1", chat_model="test", chat_context_window=1024,
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500))) as client:
            provider = ChatProvider(settings, client)
            answer = await provider.answer("question", ["large " * 300])
            assert answer.answer == "" and not answer.sources

    asyncio.run(run())
