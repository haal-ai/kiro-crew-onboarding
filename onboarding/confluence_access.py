"""Vendored read-only access subset from Confluence Publisher. Cookies stay in memory."""
import asyncio,json,os
import requests
_DEFAULT_TIMEOUT=30
CDP_PORT=9222

class CookieBundle(dict):
    """Legacy mapping plus original domain/path metadata, retained only in memory."""
    def __init__(self):
        super().__init__();self.scoped_cookies=[]

class _TimeoutSession(requests.Session):
    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", _DEFAULT_TIMEOUT)
        return super().request(*args, **kwargs)

def _new_session() -> requests.Session:
    return _TimeoutSession()

def build_session_from_cookies(cookies: dict) -> requests.Session:
    s = _new_session()
    if isinstance(cookies,CookieBundle):
        for cookie in cookies.scoped_cookies:
            s.cookies.set(cookie['name'],cookie['value'],domain=cookie['domain'],path=cookie.get('path','/'),secure=cookie.get('secure',False))
    else:
        for name, value in cookies.items():s.cookies.set(name, value)
    s.headers.update({
        "User-Agent": "kiro-crew-confluence-publisher/0.1.0 (kirocrew-app)",
        "Accept": "application/json",
    })
    return s

def read_cdp_cookies(port: int = 0, host_filter: str = "atlassian",
                     timeout: float = 10.0) -> dict:
    """Read Confluence cookies from a Chrome running with --remote-debugging-port.

    This is the PRIMARY cookie source. The on-disk-DB path below cannot be
    relied on: current Chrome (154 on macOS, verified) no longer encrypts
    cookie values with the classic PBKDF2("saltysalt", 1003) key, so every
    AES-GCM open fails with InvalidTag and the DB read silently yields {}.
    Asking the live browser over CDP sidesteps decryption entirely.

    Runs its own event loop in a worker thread, so it is safe to call from a
    synchronous function that is itself invoked inside an aiohttp handler.
    Returns {} when no debugging Chrome is reachable.
    """
    import threading
    import urllib.request

    port = port or CDP_PORT
    box: dict = {}

    def _work() -> None:
        async def _go() -> dict:
            import websockets  # only needed on this path

            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/json/version", timeout=3) as resp:
                ws_url = json.loads(resp.read().decode())["webSocketDebuggerUrl"]
            async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
                await ws.send(json.dumps({"id": 1, "method": "Storage.getCookies"}))
                while True:
                    msg = json.loads(await ws.recv())
                    if msg.get("id") == 1:
                        return msg.get("result", {}).get("cookies", []) or []

        loop = asyncio.new_event_loop()
        try:
            box["cookies"] = loop.run_until_complete(
                asyncio.wait_for(_go(), timeout))
        except Exception as e:  # no debug Chrome, or CDP refused
            box["error"] = e
        finally:
            loop.close()

    t = threading.Thread(target=_work, daemon=True)
    t.start()
    t.join(timeout + 5)

    out = CookieBundle()
    for c in box.get("cookies") or []:
        domain=(c.get('domain') or '').lstrip('.').lower()
        match=(host_filter.lower()==domain or host_filter.lower().endswith('.'+domain)) if '.' in host_filter else host_filter in domain
        if domain and match:
            out[c["name"]] = c["value"]
            out.scoped_cookies.append(c)
    return out
