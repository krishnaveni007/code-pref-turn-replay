# Turn-replay eval base image: Python 3.12 + Node 22 + Go 1.26 + bun + git + Claude Code pinned to the host version (2.1.273).
# Go and bun were added (tag -tc1; -tc3 = + mise; -tc4 = + gcc for cgo; -tc2 = Go 1.26.4, the repos' go.mod need 1.26.2-1.26.4) because ~60 replays could not build/test (no go, mise, bun) and blamed the sandbox.
# Per-point task images (tasks/<name>/environment/Dockerfile) build FROM this and add the repo, the proxy remote,
# the replay sandbox and the restored session.
FROM python:3.12-slim
ARG CC_VERSION=2.1.273
ARG GO_VERSION=1.26.4
RUN apt-get update && apt-get install -y --no-install-recommends git curl ca-certificates ripgrep jq procps gcc libc6-dev \
 && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - && apt-get install -y --no-install-recommends nodejs \
 && npm install -g @anthropic-ai/claude-code@${CC_VERSION} pnpm@9 bun && pip install --no-cache-dir uv \
 && curl -fsSL "https://go.dev/dl/go${GO_VERSION}.linux-$(dpkg --print-architecture).tar.gz" | tar -C /usr/local -xz \
 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 agent && mkdir -p /app /logs/agent && chown -R agent /app /logs
USER agent
# mise (tool runner used by e.g. entireio/cli's mise.toml tasks); tools are installed per task at build, offline at runtime
RUN curl -fsSL https://mise.run | sh
# runtime is offline: modules come from the per-task deps layer (go mod download at build); a missing one fails fast
ENV PATH=/usr/local/go/bin:/home/agent/go/bin:/home/agent/.local/bin:/home/agent/.local/share/mise/shims:$PATH GOFLAGS=-buildvcs=false GOPROXY=off GOTOOLCHAIN=local
WORKDIR /app
