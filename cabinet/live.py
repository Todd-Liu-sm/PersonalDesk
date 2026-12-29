"""推送失效通知，正文本身始终由有权限的读取接口交付。"""

import asyncio
from collections import defaultdict
from contextlib import contextmanager, suppress

from fastapi import WebSocketDisconnect

from .core import latest


class Pulse:
    """只在事件循环改订阅表。先订阅再查库，避免丢掉恰好在两步间发生的写入。"""

    def __init__(self, libraries):
        self.libraries = libraries
        self.listeners = defaultdict(set)
        self.loop = None

    @contextmanager
    def listen(self, key):
        flag = asyncio.Event()
        self.listeners[key].add(flag)
        try:
            yield flag
        finally:
            self.listeners[key].discard(flag)
            if not self.listeners[key]:
                self.listeners.pop(key, None)

    def wake(self, key):
        for flag in self.listeners.get(key, ()):
            flag.set()

    def notify(self, key):
        if self.loop is not None and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.wake, key)

    def cursor(self, key):
        with self.libraries.open(key) as db:
            return latest(db)

    async def stream(self, socket, key):
        with self.listen(key) as flag:
            closed = asyncio.create_task(socket.receive())
            try:
                cursor = -1
                while not closed.done():
                    flag.clear()
                    current = await asyncio.to_thread(self.cursor, key)
                    if current != cursor:
                        cursor = current
                        await socket.send_json({"rev": current})
                    changed = asyncio.create_task(flag.wait())
                    try:
                        await asyncio.wait(
                            [changed, closed], timeout=25, return_when=asyncio.FIRST_COMPLETED
                        )
                    finally:
                        changed.cancel()
                        with suppress(asyncio.CancelledError):
                            await changed
            finally:
                closed.cancel()
                with suppress(asyncio.CancelledError, WebSocketDisconnect):
                    await closed
