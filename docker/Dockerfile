# Turn-replay eval base image: Python 3.12 + Node 22 + git + Claude Code pinned to the host version (2.1.273).
# Per-point task images (tasks/<name>/environment/Dockerfile) build FROM this and add the repo, the proxy remote,
# the replay sandbox and the restored session.
FROM python:3.12-slim
ARG CC_VERSION=2.1.273
RUN apt-get update && apt-get install -y --no-install-recommends git curl ca-certificates ripgrep jq procps \
 && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - && apt-get install -y --no-install-recommends nodejs \
 && npm install -g @anthropic-ai/claude-code@${CC_VERSION} pnpm@9 && pip install --no-cache-dir uv \
 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 agent && mkdir -p /app /logs/agent && chown -R agent /app /logs
USER agent
ENV PATH=/home/agent/.local/bin:$PATH
WORKDIR /app
