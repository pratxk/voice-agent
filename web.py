"""Local web launcher:  uv run web.py   then open http://localhost:8000
Needs the agent worker running in another terminal:  uv run agent.py dev
Each "Start" creates a fresh room and dispatches support-agent with {"domain": ...} via the token."""
import json
import os
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from livekit.api import AccessToken, RoomAgentDispatch, RoomConfiguration, VideoGrants

from core import config  # loads .env.local

DOMAINS = ("bank", "hospital")  # must match core.session.DOMAINS keys (kept literal: avoids loading agents here)
PAGE = Path(__file__).parent / "web" / "index.html"
PORT = int(os.getenv("WEB_PORT", "8765"))


def token(domain: str) -> dict:
    room = f"{domain}-{uuid.uuid4().hex[:8]}"  # new room each time: token dispatch only fires on room creation
    jwt = (AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
           .with_identity(f"caller-{uuid.uuid4().hex[:6]}").with_name("Caller")
           .with_grants(VideoGrants(room_join=True, room=room))
           .with_room_config(RoomConfiguration(agents=[
               RoomAgentDispatch(agent_name="support-agent", metadata=json.dumps({"domain": domain}))]))
           .to_jwt())
    return {"url": os.environ["LIVEKIT_URL"], "token": jwt, "room": room}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path == "/":
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if url.path == "/token":
            domain = parse_qs(url.query).get("domain", [""])[0]
            if domain not in DOMAINS:
                return self._send(400, b'{"error":"unknown domain"}', "application/json")
            return self._send(200, json.dumps(token(domain)).encode(), "application/json")
        self._send(404, b"not found", "text/plain")


if __name__ == "__main__":
    config.require("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
    # ponytail: localhost only, no auth on /token; add auth before exposing this anywhere
    print(f"Open http://localhost:{PORT}  (agent worker must be running: uv run agent.py dev)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
