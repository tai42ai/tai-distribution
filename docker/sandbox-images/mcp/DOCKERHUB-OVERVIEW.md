# tai-sandbox-mcp

The command image of the [tai42 platform](https://github.com/tai42ai/tai42): the runtime a command connector's MCP server runs in, inside a sandbox session. It carries `python` with `uv` (`uvx`), and Node.js with `npm` (`npx`), on the non-root user `sandbox` whose home is `/home/sandbox`, with `/workspace` as the working directory. It holds no MCP server, no platform code and no credentials.

- **Docs:** [docs.tai42.ai/operate/sandbox](https://docs.tai42.ai/operate/sandbox)
- **Distribution (Dockerfile, release CI):** [tai42ai/tai-distribution](https://github.com/tai42ai/tai-distribution)
- **Mirror:** `ghcr.io/tai42ai/tai-sandbox-mcp`

## How to use this image

The image is not run by hand. The platform's sandbox provider starts a session from it and runs the connector's command there: `uvx <package>` or `npx -y <package>` fetches the package into the session's home at its first start.

Point the platform at the image **by digest**; a bare tag is refused:

```sh
CONNECTORS_COMMAND_IMAGE=docker.io/tai42/tai-sandbox-mcp@sha256:<digest>
```

An MCP server that needs more than this image holds needs another image: build one `FROM` this one, keep the user `sandbox` and its home `/home/sandbox`, and name its digest in the same setting.

## Tags

Distribution semver — `X.Y.Z`, `X.Y`, `X`, and `latest` — cut on the same release as the platform image. Every manifest list is multi-arch (amd64 + arm64), trivy-gated before push, and cosign-keyless-signed in both registries.

## License

Apache-2.0. The full source of the image build lives in [tai42ai/tai-distribution](https://github.com/tai42ai/tai-distribution).
