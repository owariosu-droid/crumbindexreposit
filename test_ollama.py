import asyncio
from datetime import datetime, timezone
from aiohttp import web
from aiohttp.test_utils import TestServer
import ai_answer as ai


async def check():
    ai.MODEL = "llama3.2:3b"
    assert ai.BASE == "http://127.0.0.1:11434/api/"
    app = web.Application()
    active = 0
    calls = []

    async def tags(request):
        return web.json_response({"models": [{"name": ai.MODEL}]})

    async def chat(request):
        nonlocal active
        payload = await request.json()
        assert "tools" not in payload and not active
        active += 1
        calls.append(payload["messages"][1]["content"])
        await asyncio.sleep(0.03)
        active -= 1
        return web.json_response({"message": {"content": '{"claims":[]}'}})

    app.router.add_get("/api/tags", tags)
    app.router.add_post("/api/chat", chat)

    async def ask(word):
        return await ai.summarize(
            "when?",
            dict(terms=["shift"], topic="schedule"),
            [dict(created_at=datetime.now(timezone.utc), kind="message", snippet=word)],
        )

    async with TestServer(app) as server:
        ai.BASE = str(server.make_url("/api/"))
        assert await asyncio.gather(ask("alpha"), ask("beta")) == [[], []]
        assert all(("alpha" in c) != ("beta" in c) for c in calls)
    assert await ask("offline") is None
    print("Local protocol, isolation, concurrency and fallback passed")


if __name__ == "__main__":
    asyncio.run(check())
