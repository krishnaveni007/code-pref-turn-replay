#!/usr/bin/env python3
"""Root-owned model proxy for condition hooks that call a model at runtime (LiveAsset's match/check).

Claude Code removes CLAUDE_CODE_OAUTH_TOKEN from hook environments (checked in CC 2.1.273), so a hook cannot call
`claude -p` itself. ReplayClaudeCode starts this script as root with the token in its environment only (never on a
command line, in a file or in a log; root's /proc/<pid>/environ is unreadable to the agent user). It listens on
127.0.0.1:7788; POST {"prompt", "system", "model"} runs one tool-free `claude -p` in a fresh config dir and returns
Claude Code's JSON result (result text, cost, usage, is_error). Stdlib only.
"""
import json
import os
import shutil
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 7788
KEEP = {"PATH", "HOME", "LANG", "LC_ALL", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_FORCE_OAUTH"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):  # no request logging (prompts hold participant text)
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        cfg, cwd = tempfile.mkdtemp(prefix="mp-cfg-"), tempfile.mkdtemp(prefix="mp-cwd-")
        env = {k: v for k, v in os.environ.items() if k in KEEP}
        env["CLAUDE_CONFIG_DIR"] = cfg
        try:
            r = subprocess.run(["claude", "-p", "--model", req["model"], "--tools", "", "--system-prompt",
                                req["system"], "--no-session-persistence", "--disable-slash-commands",
                                "--strict-mcp-config", "--output-format", "json"],
                               input=req["prompt"], capture_output=True, text=True, cwd=cwd, env=env, timeout=540)
            try:
                out = json.loads(r.stdout)
            except json.JSONDecodeError:
                out = {"is_error": True, "result": f"claude exited {r.returncode}: {r.stderr[-300:]}"}
        except subprocess.TimeoutExpired:
            out = {"is_error": True, "result": "timeout"}
        finally:
            shutil.rmtree(cfg, ignore_errors=True)
            shutil.rmtree(cwd, ignore_errors=True)
        body = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
