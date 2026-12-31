# The machine coding agents work on in benchmark/compare.py: every stack's toolchain, Claude Code and
# wheeling (from this checkout). The hidden checks run in it too, with the network off.
# Build context: the repository root (see Dockerfile.dockerignore).
FROM node:24-trixie-slim AS node
FROM golang:1-trixie AS go
FROM rust:1-slim-trixie AS rust

FROM python:3.13-trixie
RUN apt-get update && apt-get install -y --no-install-recommends \
      openjdk-21-jdk-headless maven jq poppler-utils zbar-tools fontconfig fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/ /usr/local/
COPY --from=go /usr/local/go /usr/local/go
COPY --from=rust /usr/local/cargo/bin /usr/local/cargo/bin
COPY --from=rust /usr/local/rustup /usr/local/rustup
ENV RUSTUP_HOME=/usr/local/rustup PATH=/usr/local/cargo/bin:/usr/local/go/bin:$PATH

ARG CLAUDE_CODE_VERSION=2.1.358
RUN npm install -g @anthropic-ai/claude-code@${CLAUDE_CODE_VERSION} && pip install --no-cache-dir uv
COPY . /opt/src
RUN python -m venv /opt/wheeling && /opt/wheeling/bin/pip install --no-cache-dir /opt/src \
    && ln -s /opt/wheeling/bin/wheeling /usr/local/bin/wheeling && rm -rf /opt/src

# The host user's id, so files in the mounted project belong to that user (and Claude Code refuses to
# skip permission prompts as root).
ARG UID=1000
RUN useradd --create-home --uid ${UID} bench && mkdir -p /app /home/build && chown bench /app /home/build
USER bench
WORKDIR /app
