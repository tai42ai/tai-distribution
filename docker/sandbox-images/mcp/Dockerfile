# Command image — the image a command connector's MCP server runs in: Python
# with uv (`uvx`), and Node.js with npm (`npx`). A launcher fetches its package
# into the session's home at the server's first start, so NO MCP server, NO
# platform code and NO credentials are baked. Consumed BY DIGEST (…@sha256:…),
# cosign-signed at publish.
FROM python:3.13-slim

LABEL org.opencontainers.image.title="tai-sandbox-mcp" \
      org.opencontainers.image.description="Command image for command connectors' MCP servers: Python with uv (uvx), Node.js with npm (npx); no platform code and no credentials." \
      org.opencontainers.image.vendor="tai42" \
      org.opencontainers.image.url="https://tai42.ai" \
      org.opencontainers.image.source="https://github.com/tai42ai/tai-distribution" \
      org.opencontainers.image.licenses="Apache-2.0"

# The slim tag lags the debian security repo (the release trivy gate fails on
# fixable CRITICAL/HIGH CVEs); apply the security updates the tag has not
# absorbed yet. SECURITY_UPDATES_EPOCH changes on every build so this layer is
# never served from the layer cache: a reused layer would skip uploads published
# after it was built. Referencing the arg in the RUN is what invalidates its
# cache. Node.js and npm come from the base's Debian release in this layer, so
# they carry the same current fixes.
ARG SECURITY_UPDATES_EPOCH
RUN echo "security-updates epoch: ${SECURITY_UPDATES_EPOCH}" \
 && apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends nodejs npm \
 && rm -rf /var/lib/apt/lists/*

# The base interpreter's pip vendors its own copies of several libraries (certifi
# among them) at the version the base bundles, which can sit behind a published
# fix the vulnerability gate refuses; hold pip at the release whose vendored
# copies are current.
RUN python -m pip install --no-cache-dir --upgrade "pip>=26.3"

# Pinned uv binaries from the official distroless image.
COPY --from=ghcr.io/astral-sh/uv:0.11.26 /uv /uvx /usr/local/bin/

# Non-root runtime user (uid 1000). The session never needs root.
RUN groupadd --gid 1000 sandbox \
 && useradd --uid 1000 --gid 1000 --create-home --shell /usr/sbin/nologin sandbox

# Build-time smoke: both launchers and their runtimes must run on this arch.
RUN python --version \
 && uvx --version \
 && node --version \
 && npx --version

# /workspace owned by uid 1000 so a fresh named volume mounted here seeds
# uid-1000-writable: it is the session's workspace root, which the session
# writes.
RUN mkdir -p /workspace && chown 1000:1000 /workspace

WORKDIR /workspace
USER 1000:1000
