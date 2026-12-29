"""Host-side proxy: Anthropic Messages API in (Claude Code), OpenAI Responses or Gemini generateContent out.

  server.py   HTTP server, retries, usage log; `python -m tre.proxy.server KEY -- CMD...` runs CMD with a proxy up
  openai.py   Messages <-> OpenAI Responses API
  gemini.py   Messages <-> Gemini generateContent (API key or Vertex AI)

The provider key stays on the host; the container gets the proxy's URL and a random per-run token.
"""
