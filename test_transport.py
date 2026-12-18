import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from aiohttp import web
import ai_answer as ai


class PrivateTransport(unittest.IsolatedAsyncioTestCase):
    async def test_private_socket_and_fail_closed(self):
        async def tags(request):
            return web.json_response({"models": [{"name": "test"}]})

        async def chat(request):
            return web.json_response({"message": {"content": "private response"}})

        app = web.Application()
        app.router.add_get("/api/tags", tags)
        app.router.add_post("/api/chat", chat)
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "ollama.sock"
                with patch.multiple(
                    ai, PRIVATE=True, SOCKET=path, MODEL="test", BACKUP=""
                ):
                    self.assertFalse(await ai.available(ai.BASE, "test"))
                    await web.UnixSite(runner, str(path)).start()
                    path.chmod(0o600)
                    self.assertEqual(await ai.general("hi", []), "private response")
                    path.chmod(0o666)
                    self.assertFalse(await ai.available(ai.BASE, "test"))
        finally:
            await runner.cleanup()
