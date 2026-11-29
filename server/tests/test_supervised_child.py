"""A real Server and a real Streamer around a stand-in ffmpeg that exits at once (D-28)."""
import asyncio
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from control_harness import STAND_IN, Client, fd_listing, fd_settled, srv
from loader import AsyncStrictTestCase


class SupervisedCrashLoopTest(AsyncStrictTestCase):
    async def test_crash_loop_ends_fatal_and_leaks_nothing(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        script = Path(tmp.name) / "fake-ffmpeg"
        with open(script, "w") as f:
            f.write(STAND_IN)
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        for p in (mock.patch.object(srv, "FFMPEG", str(script)),
                  mock.patch.dict(os.environ, {"FAKE_MODE": "exit"}),
                  mock.patch.object(srv, "RESTART_DELAYS", (0.0, 0.0, 0.0))):
            p.start()
            self.addCleanup(p.stop)
        server = srv.Server(dict(srv.DEFAULT_CONFIG, source="demo"))
        hooks = []

        async def hook(name):
            hooks.append(name)

        server.run_hook = hook
        before = fd_listing()
        tcp = await asyncio.start_server(server.handle, "127.0.0.1", 0)
        port = tcp.sockets[0].getsockname()[1]
        client = Client(*await asyncio.open_connection("127.0.0.1", port))
        try:
            await client.send({"type": "hello", "video_port": 47301, "audio_port": 47302})
            replies = [await client.recv(10) for _ in range(5)]
        finally:
            await client.close()
            await server.shutdown()
            tcp.close()
            await tcp.wait_closed()
        self.assertEqual([r["type"] for r in replies], ["ok", "error", "error", "error", "error"])
        self.assertEqual([r.get("fatal") for r in replies[1:]], [None, None, None, True])
        self.assertEqual(replies[1]["message"], "capture restarted: fake ffmpeg: boom")
        self.assertEqual(replies[4]["message"], "ffmpeg exited: fake ffmpeg: boom")
        self.assertEqual(hooks, ["pre_start", "post_stop"])
        self.assertIsNone(server.session)
        self.assertEqual(await fd_settled(before), "")
        with self.assertRaises(ChildProcessError):
            os.waitpid(-1, os.WNOHANG)


if __name__ == "__main__":
    unittest.main()
