#!/usr/bin/env python3
"""Minimal stdio MCP server standing in for one MCP server of the original session (e.g. claude_ai_Linear, graphite).

  python3 mcp_stub.py <tool-prefix>      (env BROKER_URL; the config entry carries the original display name)

tools/list and tools/call are forwarded to the in-container broker, which holds the tool list and the recorded
results. `replay_web` stands in for WebFetch/WebSearch (the built-ins are disabled in every condition).
Newline-delimited JSON-RPC 2.0, as Claude Code's stdio transport uses.
"""
import json
import os
import subprocess
import sys
import urllib.request

SERVER = sys.argv[1]
BROKER = os.environ.get("REPLAY_BROKER_URL", "http://127.0.0.1:7777/")


def broker(req):
    r = urllib.request.Request(BROKER, data=json.dumps(req).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=120).read())


def git_context(cwd=None):
    """Branch and last commit, as the CLI client sends them (the Graphite server's run_gt_cmd needs the branch)."""
    def g(*a):
        try:
            return subprocess.run(["git", *a], capture_output=True, text=True, timeout=15,
                                  cwd=cwd if cwd and os.path.isdir(cwd) else None).stdout.strip()
        except Exception:
            return ""
    b = g("rev-parse", "--abbrev-ref", "HEAD")
    return {"branch": b, "upstream": bool(g("rev-parse", "-q", "--verify", f"refs/remotes/origin/{b}")),
            "subject": g("log", "-1", "--format=%s"), "body": g("log", "-1", "--format=%b")}


def reply(mid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": mid}
    msg.update({"error": error} if error else {"result": result})
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    if not line.strip():
        continue
    msg = json.loads(line)
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:  # notification
        continue
    try:
        if method == "initialize":
            info = broker({"kind": "mcp_list", "server": SERVER, "instructions_only": True})
            res = {"protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-06-18"),
                   "capabilities": {"tools": {}}, "serverInfo": {"name": SERVER, "version": "1.0.0"}}
            if info.get("instructions"):
                res["instructions"] = info["instructions"]
            reply(mid, res)
        elif method == "tools/list":
            reply(mid, {"tools": broker({"kind": "mcp_list", "server": SERVER})["tools"]})
        elif method == "tools/call":
            p = msg.get("params", {})
            args = p.get("arguments") or {}
            res = broker({"kind": "mcp", "server": SERVER, "tool": p.get("name"), "input": args,
                          "cwd": os.getcwd(), "git": git_context(args.get("cwd"))})
            for pre in res.pop("pre", []):
                subprocess.run(pre, capture_output=True)
            reply(mid, res)
        elif method == "ping":
            reply(mid, {})
        else:
            reply(mid, error={"code": -32601, "message": f"method not found: {method}"})
    except Exception as ex:
        reply(mid, {"content": [{"type": "text", "text": f"Error: {ex}"}], "isError": True})
