# Claude session image — carries the claude-agent-sdk, its bundled real
# `claude` CLI, and the git, curl, Node.js and npm the CLI's own features assume,
# and NOTHING consumer-specific: NO engine code (written into the user's home at
# every session start), NO credentials. One published digest stays
# plugin-version-agnostic and serves every plugin version. Consumed BY DIGEST
# (…@sha256:…), cosign-signed at publish.
FROM python:3.13-slim

LABEL org.opencontainers.image.title="tai-sandbox-claude-code" \
      org.opencontainers.image.description="Pinned session image for claude_code sessions: claude-agent-sdk plus its bundled claude CLI, with git, curl, Node.js and npm; no engine code and no credentials." \
      org.opencontainers.image.vendor="tai42" \
      org.opencontainers.image.url="https://tai42.ai" \
      org.opencontainers.image.source="https://github.com/tai42ai/tai-distribution" \
      org.opencontainers.image.licenses="Apache-2.0"

# The slim tag lags the debian security repo (the release trivy gate fails on
# fixable CRITICAL/HIGH CVEs); apply the security updates the tag has not
# absorbed yet — the same posture as the platform image. SECURITY_UPDATES_EPOCH
# changes on every build so this layer is never served from the layer cache: a
# reused layer would skip uploads published after it was built, scanning and
# shipping a package version behind a published Debian fix. Referencing the arg
# in the RUN is what invalidates its cache. git, curl, Node.js and npm come from
# the base's Debian release in this layer, so they carry the same current fixes.
ARG SECURITY_UPDATES_EPOCH
RUN echo "security-updates epoch: ${SECURITY_UPDATES_EPOCH}" \
 && apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends git curl nodejs npm \
 && rm -rf /var/lib/apt/lists/*

# The base interpreter's pip vendors its own copies of several libraries (certifi
# among them) at the version the base bundles, which can sit behind a published
# fix the vulnerability gate refuses; hold pip at the release whose vendored
# copies are current, the same floor the platform image's venv carries.
RUN python -m pip install --no-cache-dir --upgrade "pip>=26.2.2"

# Non-root runtime user (uid 1000). The session never needs root.
RUN groupadd --gid 1000 sandbox \
 && useradd --uid 1000 --gid 1000 --create-home --shell /usr/sbin/nologin sandbox

# The SDK pin is the single source in requirements.txt beside this Dockerfile.
# The wheel bundles the real Claude Code CLI as a self-contained native binary
# under the package (no console-script), so after install surface it on PATH
# with a symlink to the bundled binary — never a second copy. The SDK resolves
# the same bundled binary internally; the symlink makes `claude` directly
# invokable (the build smoke below and any exec into a session).
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 && rm -f /tmp/requirements.txt \
 && ln -s "$(python -c 'import os, claude_agent_sdk as c; print(os.path.join(os.path.dirname(c.__file__), "_bundled", "claude"))')" /usr/local/bin/claude

# Build-time smoke: the SDK must import, its bundled `claude` CLI must be present
# and runnable on this arch, and git, curl, node and npm must run. Fails the build
# loudly if the pinned wheel is arch-incomplete or ships without its bundled
# binary, or a tool is missing.
RUN claude --version \
 && python -c "import claude_agent_sdk" \
 && git --version \
 && curl --version \
 && node --version \
 && npm --version

# /workspace owned by uid 1000 so a fresh named volume mounted here seeds
# uid-1000-writable: it is the session's workspace root, which the session
# writes (the engine's own files live under $HOME/.tai42, never here); without
# this the first turn fails EACCES.
RUN mkdir -p /workspace && chown 1000:1000 /workspace

WORKDIR /workspace
USER 1000:1000
