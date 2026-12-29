"""The proxy server, and a wrapper that runs a command with a proxy up:

  python -m tre.proxy.server gpt-6.2-sol -- harbor run ...      (or the Harbor model string)

The command gets ANTHROPIC_BASE_URL (an address of this machine that containers can reach, see container_route),
ANTHROPIC_AUTH_TOKEN (random, valid for this run only) and TRE_PROXY_LOG (one JSON line per upstream request: tokens,
cost, seconds, status; no message text). The replay agent copies that log into the trial.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

from tre import actors, config
from tre.proxy.common import Reply, Upstream, reply_key, sse
from tre.proxy.gemini import Gemini
from tre.proxy.openai import OpenAI

TRIES, PING_S = 4, 10.0
# A model may think silently for minutes, so the read timeout is long. TCP keepalive tells that apart from a connection
# the network dropped: about 60 s without an answer to the probes, then the request is retried.
KEEPALIVE = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1),
             (socket.IPPROTO_TCP, getattr(socket, "TCP_KEEPIDLE", None) or socket.TCP_KEEPALIVE, 20),
             (socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10), (socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 4)]
# the wrapped command sees the proxy under every name Harbor looks up; real values (also in .env) must not reach it
KEY_VARS = ("ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
            "GOOGLE_GENERATIVE_AI_API_KEY")
URL_VARS = ("ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "OPENAI_API_BASE", "GEMINI_BASE_URL", "GEMINI_API_BASE")
# Vertex settings Harbor would forward to the container; blank, not unset, or it reloads them from .env
BLANK_VARS = ("GOOGLE_GENAI_USE_ENTERPRISE", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION",
              "GOOGLE_APPLICATION_CREDENTIALS")


def provider(actor: actors.Actor):
    """The actor's translator with its key: repo .env first (a stale key in the shell must not win), then the
    environment, then TRE_TOKEN_ENV_FILE."""
    model = actor.model_id
    if base := os.environ.get("TRE_PROXY_UPSTREAM"):  # tests: a fake provider, never a real key
        return OpenAI(model, "test-key", base) if actor.route == "openai" else Gemini(model, "test-key", base_url=base)
    if actor.route == "openai":
        if not (key := config.provider_secret("OPENAI_API_KEY")):
            raise SystemExit(f"OPENAI_API_KEY not set (.env or env); needed for {actor.label}")
        return OpenAI(model, key, cache_key=f"tre-{uuid.uuid4().hex[:12]}")
    if (config.provider_secret("GOOGLE_GENAI_USE_ENTERPRISE") or "").lower() in ("1", "true"):  # Vertex AI
        if not (project := config.provider_secret("GOOGLE_CLOUD_PROJECT")):
            raise SystemExit("GOOGLE_GENAI_USE_ENTERPRISE is set but GOOGLE_CLOUD_PROJECT is not")
        return Gemini(model, project=project, location=config.provider_secret("GOOGLE_CLOUD_LOCATION") or "global")
    if not (key := config.provider_secret("GEMINI_API_KEY")):
        raise SystemExit(f"GEMINI_API_KEY not set (.env or env); needed for {actor.label}")
    return Gemini(model, api_key=key)


class Proxy:
    def __init__(self, upstream, price: actors.Price, log: Path):
        self.up, self.price, self.log, self.token = upstream, price, log, secrets.token_urlsafe(24)
        self.replies: dict[str, list[dict]] = {}  # this run's replies in the provider's own form
        self.http = httpx.Client(timeout=httpx.Timeout(900, connect=30),
                                 transport=httpx.HTTPTransport(socket_options=KEEPALIVE))
        self.lock = threading.Lock()

    def complete(self, body: dict) -> Reply:
        payload = self.up.request(body, self.replies)
        for k in range(1, TRIES + 1):
            t0 = time.time()
            try:
                r = self._once(payload)
            except httpx.HTTPError as ex:
                err = Upstream(502, "api_error", f"{self.up.name}: {type(ex).__name__}", retry=True)
            except Upstream as ex:
                err = ex
            else:
                self._log(t0, 200, r)
                if key := reply_key(r.blocks):
                    self.replies[key] = r.raw
                return r
            self._log(t0, err.status, error=err.message)
            if not err.retry or k == TRIES:
                raise err
            time.sleep(min(2 ** k, 15))
        raise AssertionError

    def _once(self, payload: dict) -> Reply:
        with self.http.stream("POST", self.up.url(), json=payload, headers=self.up.headers()) as r:
            if r.status_code != 200:
                raise self.up.error(r.status_code, r.read().decode(errors="replace"), r.headers.get("retry-after"))
            return self.up.collect(sse(r.iter_lines()))

    def _log(self, t0: float, status: int, r: Reply | None = None, error: str | None = None) -> None:
        row = {"ts": round(t0, 1), "s": round(time.time() - t0, 1), "status": status, "model": self.up.model}
        if r:
            row |= {**r.usage.__dict__, "stop": r.stop_reason, "cost_usd": self.price.cost(r.usage)}
        if error:
            row["error"] = error[:300]
        with self.lock, open(self.log, "a") as f:
            f.write(json.dumps(row) + "\n")


def message(r: Reply, model: str) -> dict:
    u = r.usage
    return {"id": f"msg_{uuid.uuid4().hex[:24]}", "type": "message", "role": "assistant", "model": model,
            "content": r.blocks, "stop_reason": r.stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": u.input, "cache_read_input_tokens": u.cache_read,
                      "cache_creation_input_tokens": u.cache_write, "output_tokens": u.output}}


def events(m: dict):
    """A complete message as Anthropic stream events."""
    yield {"type": "message_start", "message": {**m, "content": [], "stop_reason": None}}
    for i, b in enumerate(m["content"]):
        text = b["type"] == "text"
        empty = {"text": ""} if text else {"input": {}}
        yield {"type": "content_block_start", "index": i, "content_block": {**b, **empty}}
        yield {"type": "content_block_delta", "index": i, "delta":
               {"type": "text_delta", "text": b["text"]} if text else
               {"type": "input_json_delta", "partial_json": json.dumps(b["input"], ensure_ascii=False)}}
        yield {"type": "content_block_stop", "index": i}
    yield {"type": "message_delta", "delta": {"stop_reason": m["stop_reason"], "stop_sequence": None},
           "usage": m["usage"]}
    yield {"type": "message_stop"}


def handler(proxy: Proxy):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):  # never log requests: they hold participant text
            pass

        def _json(self, status: int, obj: dict, headers: dict | None = None) -> None:
            b = json.dumps(obj).encode()
            self.send_response(status)
            for k, v in {"Content-Type": "application/json", "Content-Length": str(len(b)), **(headers or {})}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def _error(self, ex: Upstream) -> None:
            h = {"retry-after": ex.retry_after} if ex.retry_after else {}
            if not ex.retry_after and ex.status < 500 and ex.status != 429:
                h["x-should-retry"] = "false"
            self._json(ex.status, _err(ex), h)

        def do_GET(self):
            self._json(404, _err(Upstream(404, "not_found_error", "not served by the replay proxy")))

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            auth = (self.headers.get("authorization") or "").removeprefix("Bearer ")
            if not hmac.compare_digest(auth.encode(), proxy.token.encode()):
                return self._error(Upstream(401, "authentication_error", "bad proxy token"))
            if self.path.split("?")[0] != "/v1/messages":
                return self.do_GET()
            body = json.loads(raw)
            box: dict = {}

            def work():
                try:
                    box["r"] = proxy.complete(body)
                except Upstream as ex:
                    box["ex"] = ex
                except Exception as ex:  # noqa: BLE001 - a translation bug must reach the trial log
                    box["ex"] = Upstream(400, "invalid_request_error", f"replay proxy: {type(ex).__name__}: {ex}")

            t = threading.Thread(target=work, daemon=True)
            t.start()
            t.join(PING_S)
            stream = bool(body.get("stream"))
            if stream and t.is_alive():  # slow reply: open the stream and keep it alive; errors then go in-stream
                self._open()
                while t.is_alive():
                    self._event({"type": "ping"})
                    t.join(PING_S)
                if "ex" in box:
                    self._event(_err(box["ex"]))
                else:
                    for e in events(message(box["r"], body["model"])):
                        self._event(e)
                return self._close()
            t.join()
            if "ex" in box:
                return self._error(box["ex"])
            m = message(box["r"], body["model"])
            if not stream:
                return self._json(200, m)
            self._open()
            for e in events(m):
                self._event(e)
            self._close()

        def _open(self):
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()

        def _event(self, e: dict) -> None:
            self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())
            self.wfile.flush()

        def _close(self):
            self.wfile.flush()

    return H


def _err(ex: Upstream) -> dict:
    return {"type": "error", "error": {"type": ex.kind, "message": ex.message}}


@contextmanager
def serve(upstream, price: actors.Price, log: Path, host: str = "127.0.0.1", bind: str = "127.0.0.1"):
    """A running proxy on a free port of address `bind`; yields (url, token), the url naming it `host`."""
    p = Proxy(upstream, price, log)
    try:
        srv = ThreadingHTTPServer((bind, 0), handler(p))
    except OSError as ex:
        raise SystemExit(f"the model proxy cannot listen on {bind} ({ex.strerror}); rootless or remote Docker? Set "
                         "TRE_PROXY_BIND (address to listen on) and TRE_PROXY_HOST (its name in containers)") from ex
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://{host}:{srv.server_port}", p.token
    finally:
        srv.shutdown()
        srv.server_close()
        p.http.close()


def _docker(*args: str) -> str:
    r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise SystemExit(f"docker {args[0]} failed: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def container_route() -> tuple[str, str]:
    """(host, bind): the name containers use for this machine, and the address the proxy listens on for them.

    Docker Desktop forwards host.docker.internal to the host's loopback. A plain Linux engine does not, so there the
    proxy listens on the default bridge's gateway (usually 172.17.0.1): an address of this machine that containers on
    any Docker network can reach, and other machines cannot. TRE_PROXY_HOST / TRE_PROXY_BIND override."""
    host, bind = os.environ.get("TRE_PROXY_HOST"), os.environ.get("TRE_PROXY_BIND")
    if host or bind:
        return host or bind, bind or "127.0.0.1"
    if sys.platform != "linux" or _docker("info", "--format", "{{.OperatingSystem}}") == "Docker Desktop":
        return "host.docker.internal", "127.0.0.1"
    gateways = _docker("network", "inspect", "bridge", "--format", "{{range .IPAM.Config}}{{.Gateway}} {{end}}").split()
    if not (v4 := [g for g in gateways if "." in g]):
        raise SystemExit("Docker's default bridge has no IPv4 gateway: set TRE_PROXY_BIND and TRE_PROXY_HOST")
    return v4[0], v4[0]


def container_check(upstream, price: actors.Price, log: Path, image: str) -> str | None:
    """None if a container on its own network, as in a trial, reaches a proxy on this machine; else what went wrong."""
    host, bind = container_route()
    net = f"tre-ping-{uuid.uuid4().hex[:8]}"
    with serve(upstream, price, log, host, bind) as (url, _):
        _docker("network", "create", net)
        try:
            r = subprocess.run(["docker", "run", "--rm", "--network", net, "--entrypoint", "curl", image, "-s", "-m",
                                "10", "-o", "/dev/null", "-w", "%{http_code}", url], capture_output=True, text=True,
                               timeout=120)
        finally:
            subprocess.run(["docker", "network", "rm", net], capture_output=True, timeout=60)
    if r.stdout.strip() == "404":  # the proxy's own answer to a GET
        return None
    return (f"a container cannot reach the proxy at {url} (curl exit {r.returncode}). A firewall on this machine is "
            f"the usual cause; with ufw: sudo ufw allow in from 172.16.0.0/12 to {bind} proto tcp")


def main(argv: list[str]) -> int:
    key, sep, *cmd = argv
    assert sep == "--" and cmd, __doc__
    actor = actors.ACTORS.get(key) or actors.by_harbor_model(key)
    if actor is None or actor.route == "anthropic":
        raise SystemExit(f"no proxied actor model {key!r}")
    fd, log = tempfile.mkstemp(prefix="tre_proxy_", suffix=".jsonl")
    os.close(fd)
    try:
        with serve(provider(actor), actor.price, Path(log),
                   *container_route()) as (url, token):
            env = {**os.environ, **dict.fromkeys(KEY_VARS, token), **dict.fromkeys(URL_VARS, url),
                   **dict.fromkeys(BLANK_VARS, ""), "TRE_PROXY_LOG": log}
            return subprocess.run(cmd, env=env, check=False).returncode
    finally:
        os.unlink(log)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
