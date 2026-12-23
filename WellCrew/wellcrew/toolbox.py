"""Ajanların araç kutusu: MCP sunucularına araç çağrısı gönderir.

MCPToolbox: iki MCP sunucusunu (sağlık verisi, takvim) ayrı programlar olarak başlatır ve
onlarla MCP protokolüyle konuşur. Ürünün normal çalışma şekli budur.
DirectToolbox: aynı araç fonksiyonlarını MCP'siz, doğrudan çağırır. Testler ve öğrenme
deneyi gibi binlerce çağrı yapan işler için (çok daha hızlı). Cevapların biçimi aynıdır.

Kullanım: toolbox.call("health", "get_metrics", start="2026-10-01", end="2026-10-27")
"""
import asyncio
import concurrent.futures
import json
import os
import sys
import threading

from . import config
from .mcp_servers import USER_KEY

SERVERS = {"health": "wellcrew.mcp_servers.health_server",
           "calendar": "wellcrew.mcp_servers.calendar_server"}


class ToolError(Exception):
    pass


class DirectToolbox:
    kind = "direct"

    def __init__(self):
        from .mcp_servers import calendar_server, health_server
        self.tools = {"health": health_server.TOOLS, "calendar": calendar_server.TOOLS}
        self.log = []

    def call(self, server: str, tool: str, **args):
        self.log.append((server, tool))
        try:
            result = self.tools[server][tool](**args)
        except ValueError as e:
            raise ToolError(str(e)) from e
        return json.loads(json.dumps(result, ensure_ascii=False, default=str))

    def list_tools(self) -> dict:
        return {s: sorted(t) for s, t in self.tools.items()}

    def close(self):
        pass


class MCPToolbox:
    kind = "mcp"

    def __init__(self, timeout=60):
        self.sessions, self.tool_names, self.log = {}, {}, []
        self.loop = asyncio.new_event_loop()
        self._ready = concurrent.futures.Future()
        self._stop = None
        threading.Thread(target=self.loop.run_forever, daemon=True, name="wellcrew-mcp").start()
        asyncio.run_coroutine_threadsafe(self._main(), self.loop)
        self._ready.result(timeout=timeout)       # sunucular açılana kadar bekle (hata varsa burada çıkar)

    async def _main(self):
        from contextlib import AsyncExitStack

        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        self._stop = asyncio.Event()
        try:
            async with AsyncExitStack() as stack:
                env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
                       "WELLCREW_DATA": str(config.DATA_DIR),     # sunucular aynı veritabanını kullansın
                       "WELLCREW_REQUIRE_USER": "1" if config.REQUIRE_USER else "0",
                       "PYTHONPATH": str(config.ROOT) + os.pathsep + os.environ.get("PYTHONPATH", "")}
                for name, module in SERVERS.items():
                    params = StdioServerParameters(command=sys.executable, args=["-m", module], env=env,
                                                   cwd=str(config.ROOT))
                    read, write = await stack.enter_async_context(stdio_client(params, errlog=sys.__stderr__))
                    session = await stack.enter_async_context(ClientSession(read, write))
                    await session.initialize()
                    self.sessions[name] = session
                    self.tool_names[name] = sorted(t.name for t in (await session.list_tools()).tools)
                self._ready.set_result(True)
                await self._stop.wait()
        except BaseException as e:      # noqa: BLE001 - açılış hatasını çağırana ilet
            if not self._ready.done():
                self._ready.set_exception(e)

    def call(self, server: str, tool: str, **args):
        self.log.append((server, tool))
        args = {k: v for k, v in args.items() if v is not None}
        folder = config.user_dir()
        if folder is None and config.REQUIRE_USER:
            raise ToolError("Bu iş bir kullanıcıya ait değil.")
        meta = {USER_KEY: str(folder)} if folder is not None else None    # sunucu çağrıyı bu kullanıcıda çalıştırır
        fut = asyncio.run_coroutine_threadsafe(self.sessions[server].call_tool(tool, args, meta=meta), self.loop)
        result = fut.result(timeout=120)
        text = "".join(getattr(c, "text", "") for c in result.content)
        if result.isError:
            raise ToolError(text)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return result.structuredContent

    def list_tools(self) -> dict:
        return dict(self.tool_names)

    def close(self):
        if self._stop is not None:
            self.loop.call_soon_threadsafe(self._stop.set)


_toolbox = None
_lock = threading.Lock()


def get_toolbox():
    """Tek bir araç kutusu paylaşılır. WELLCREW_MCP=0 ise doğrudan çağrı kullanılır.
    MCP sunucuları açılamazsa uyarı verip doğrudan çağrıya geçer (uygulama çalışmaya devam eder)."""
    global _toolbox
    with _lock:
        if _toolbox is None:
            if os.getenv("WELLCREW_MCP", "1") == "0":
                _toolbox = DirectToolbox()
            else:
                try:
                    _toolbox = MCPToolbox()
                except Exception as e:  # noqa: BLE001
                    print(f"[WellCrew] MCP sunucuları açılamadı ({e}); doğrudan çağrıya geçiliyor.",
                          file=sys.stderr)
                    _toolbox = DirectToolbox()
        return _toolbox


def set_toolbox(tb):
    global _toolbox
    _toolbox = tb
