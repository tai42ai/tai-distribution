# tai

The official image of the [tai42 platform](https://github.com/tai42ai/tai42) — one minimal-core, multi-arch (amd64 + arm64) image that runs every deployment role. It ships the platform core, the agents plugin (`tai42-agents`, which carries the one agent kind, the coding agent), and the baked reference providers (local storage, the arq task backend, redis identity, both sandbox providers) and bakes the built Studio SPA. The conversation checkpoint runs on the baked Redis backend by default, and the image also carries the Postgres backend (with its libpq runtime) so a deployment can select it by configuration. What activates at boot is decided by your manifest and environment.

- **Docs:** [docs.tai42.ai](https://docs.tai42.ai)
- **Distribution (Compose bundle, release CI):** [tai42ai/tai-distribution](https://github.com/tai42ai/tai-distribution)
- **Mirror:** `ghcr.io/tai42ai/tai`

## How to use this image

The entrypoint is `tai`, run under the `tini` init so the container reaps the processes an exec leaves behind and forwards signals to `tai`; the default command is `serve`.

| Command | Role |
| --- | --- |
| `tai serve` | HTTP server (MCP + Studio SPA, same origin) — default |
| `tai backend worker` | Task backend worker (arq by default) |
| `tai metrics` | Standalone Prometheus metrics server |

```console
$ docker run --rm docker.io/tai42/tai:latest --help
$ docker run --rm docker.io/tai42/tai:latest doctor
```

The fastest full-stack path is the [Compose bundle](https://docs.tai42.ai/self-hosted/quickstart): serve, the backend worker, metrics, Postgres, and Redis wired together, with a one-shot `tai db migrate` that serve and the worker gate on.

```console
$ git clone https://github.com/tai42ai/tai-distribution
$ cd tai-distribution/compose
$ cp .env.example .env   # set POSTGRES_PASSWORD, pin TAI_VERSION
$ mkdir -p config && cp manifest.example.yml config/manifest.yml && cp app.env.example config/.env
$ docker compose up -d
```

## Configuration

`/app` is the config dir (and `WORKDIR`): mount your `.env` and `manifest.yml` there. The image runs as uid 1000 and writes the config dir (the settings it saves, its write locks), so a mounted directory must be writable by that uid: the Compose bundle hands it over with its `config-init` one-shot; with a bare `docker run`, mount a directory uid 1000 already owns. `TAI_CONFIG_DIR_PATH` moves the dir; `TAI_MANIFEST_PATH` moves the manifest file alone. The serve port defaults to `8000` (`--port`, or the `APP_ARGS_PORT` env var); the image `HEALTHCHECK` probes `:8000/health`. The worker serves no HTTP, so a `tai backend worker` container overrides that check with the `tai42-backend-probe` exec check, which reads the worker's liveness file (`TAI_BACKEND_LIVENESS_PATH`) from the container environment.

## Where to store data

Three mounts a real deployment must keep across container recreation, each located by an env var the server reads:

| Mount | Env var | Holds |
| --- | --- | --- |
| Config directory | `TAI_MANIFEST_PATH` (in `TAI_CONFIG_DIR_PATH`) | the manifest — the registration of every runtime-installed plugin |
| Plugins directory | `TAI_PLUGINS_DIR` (set by the image to `/app/plugins`) | the installed plugin code: the layer the in-process plugins share, and each `mcp-server` package's own environment |
| Local storage root | `STORAGE_LOCAL_ROOT_PATH` (set by the image to `/app/templates`) | the files the baked local storage provider keeps |

Persist all three, or a recreated container boots with the code and its registration out of sync and loses its stored files. The bundled Postgres and Redis keep their own named data volumes.

## Adding plugins

The image is the minimal core; channels, extra storages and backends, connectors, webhook verifiers, monitoring, accounts, and the extra tools are added per deployment:

- **Runtime, via the marketplace** — install, update, and uninstall against a running server through the marketplace API or Studio; no rebuild.
- **Build time, in a derived image** — bake a fixed set of plugins into your own image on top of this one.

`tai db migrate` discovers the migration chains of the plugins added either way.

See [Add plugins](https://docs.tai42.ai/operate#add-plugins).

## Tags

Distribution semver — `X.Y.Z`, `X.Y`, `X`, and `latest`. Each tag pins the first-party `tai42-*` packages at a matching release, so one version story covers the whole image.

## Labels

Every image the release pipeline publishes carries `ai.tai42.e2e.ref`: the `tai42-e2e-v<X>.<Y>.<Z>` release tag of the end-to-end suite that ran and passed against that image, on its own arch, before it was published. The release pipeline sets it, for stable and prerelease releases alike. Before publishing, the image boots through the Compose bundle with the auth gate on, and the suite at that tag runs against it; every test a running deployment can serve ran and none failed. Images published before the pipeline set this label carry none.

```console
$ docker image inspect --format '{{ index .Config.Labels "ai.tai42.e2e.ref" }}' docker.io/tai42/tai:latest
```

## License

Apache-2.0. The full source of the image build lives in [tai42ai/tai-distribution](https://github.com/tai42ai/tai-distribution).
