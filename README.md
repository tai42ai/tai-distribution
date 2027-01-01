# tai-distribution

[![CI](https://github.com/tai42ai/tai-distribution/actions/workflows/ci.yml/badge.svg)](https://github.com/tai42ai/tai-distribution/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

Client distribution for **tai**: the official container image, a Docker Compose
bundle, and the release CI that publishes them. One version story
pins every first-party `tai42-*` package.

## Image

`docker.io/tai42/tai` (primary) · `ghcr.io/tai42ai/tai` (mirror) — one
minimal-core, multi-arch (amd64 + arm64) image. It ships the platform core, the
agents plugin (`tai42-agents`, which carries the one agent kind, the coding
agent), and the baked reference providers — local storage, the arq task
backend, redis identity, and both sandbox providers — and bakes the built
tai-studio SPA, so a single image runs every deployment role. What activates at
boot is decided by your manifest and environment.

Every other plugin (the channels, the S3/GitHub storages, the celery/rq
backends, the connectors, the webhook verifiers, monitoring, accounts, and the
extra tools) is **not** baked in. Add the ones you need at runtime through the
[marketplace](#adding-plugins) or bake them into a
[derived image](#adding-plugins).

The image's own processes, and every process they start with the inherited
environment, run on the jemalloc allocator (Debian's `libjemalloc2`), set in the
image's environment as `LD_PRELOAD=libjemalloc.so.2`,
`MALLOC_CONF=background_thread:true` and `PYTHONMALLOC=malloc`; the third routes
the interpreter's own object allocations through jemalloc too, since CPython
otherwise serves small objects from 1 MiB arenas it maps outside `malloc` and
unmaps only when wholly empty. A host-sandbox exec runs with only its
session's environment, so it is not preloaded. The server's processes free their
request and job buffers after each burst of work; glibc's default allocator
would keep those pages resident for the life of the process, while jemalloc's
background purging returns them to the kernel over its dirty-decay period (10 s
by default) once the process idles. On arm64, where Debian builds jemalloc for
64 KiB pages, a larger share of those pages stays resident. A derived image
inherits the three variables unless it sets its own `LD_PRELOAD`, `MALLOC_CONF`
or `PYTHONMALLOC`.

### One image, three commands

The entrypoint is `tai`, run under the `tini` init so the container reaps the
processes an exec leaves behind and forwards signals to `tai`; the default
command is `serve`.

| Command | Role |
|---|---|
| `tai serve` | HTTP server (MCP + Studio SPA, same origin) — default |
| `tai backend worker` | Task backend worker (arq by default) |
| `tai metrics` | Standalone Prometheus metrics server |

```sh
docker run --rm docker.io/tai42/tai:latest --help
docker run --rm docker.io/tai42/tai:latest doctor
```

### Tags

Distribution semver — `X.Y.Z`, `X.Y`, `X`, and `latest`. Each tag pins the
`tai42-*` packages at a matching release.

### Labels

Besides the `org.opencontainers.image.*` labels, every platform image the
release pipeline publishes carries `ai.tai42.e2e.ref`: the
`tai42-e2e-v<X>.<Y>.<Z>` release tag of the end-to-end suite that ran and passed
against that image before it was published. The pipeline sets it on every arch,
for stable and prerelease releases alike; the release build refuses to start
without it. Images published before the pipeline set this label carry none.
Read it from a local image or from the registry:

```sh
docker image inspect --format '{{ index .Config.Labels "ai.tai42.e2e.ref" }}' docker.io/tai42/tai:latest
docker buildx imagetools inspect docker.io/tai42/tai:latest --format '{{json .Image}}'
```

"Passed" means: the image booted through this repository's Compose bundle with
the auth gate on, the owner key was minted through the setup door, and the
suite at that tag ran in target mode against it — every test the target can
serve ran, none failed, and at least one ran. Tests the image cannot serve as
shipped — plugin kinds the minimal core does not bake, the suite's probe tools,
or control of a stack the suite builds itself — are skipped there with their
unmet need as the reason; the run's junit report is attached to the workflow
run.

### Config

`/app` is the config dir (and `WORKDIR`): mount your `.env` and `manifest.yml`
there. `TAI_CONFIG_DIR_PATH` moves the dir; `TAI_MANIFEST_PATH` moves the
manifest file alone. The serve port defaults to `8000` (`--port`, or the
`APP_ARGS_PORT` env var); the image `HEALTHCHECK` probes `:8000/health`.
The worker serves no HTTP, so a `tai backend worker` container overrides that
check with the `tai42-backend-probe` exec check, which reads the worker's
liveness file (`TAI_BACKEND_LIVENESS_PATH`) from the container environment.

### First run

Turn the auth gate on (`ACCESS_CONTROL_ENABLE=true` in `.env`) and name an
identity provider in your `manifest.yml` (see [Config](#config) and the
commented block in `manifest.example.yml`), then initialize the deployment once
to create the owner and mint the owner's first key:

```sh
cd compose
docker compose exec serve tai setup
```

`tai setup` drives the public `POST /api/setup` door: it creates the owner
principal and prints the owner's key **once** — copy it then, it is not shown
again. Gate the door with a token: set `TAI_SETUP_TOKEN` in `config/.env` to pin
your own, or leave it unset and the server mints a one-time token and logs it once
at startup (read it from the `serve` log). Setup is one-shot — once the owner
principal exists the door answers `409` and mints nothing more, and every later
key is minted by the owner.

If the identity store is ever lost with no backup export, re-mint one surviving
owner key on the deployment host with `docker compose exec serve tai setup
--recover`; the [backup and restore
guide](https://docs.tai42.ai/operate/backup-and-restore) carries the detail.

### Adding plugins

The image is the minimal core. Add the plugins a deployment needs one of two
ways:

**Runtime, via the marketplace.** Install, update, and uninstall plugins against
a running server through the marketplace API/Studio — no rebuild. An install
builds the plugin's environment under the directory `TAI_PLUGINS_DIR` names: the
in-process plugins share one layer, which adds packages beside the image's and
never replaces one, and an `mcp-server` package gets an environment of its own.
The server then patches the manifest and reloads, so the plugin is live with no
restart — routers and middleware included. The image sets
`TAI_PLUGINS_DIR=/app/plugins`, a directory it creates writable for its non-root
user, so a deployment installs plugins out of the box; the compose bundle mounts
the `tai-plugins-data` named volume there (see [Persistence](#persistence)), so
the installs also **survive a container recreation**. An operator may point it at
another writable, mounted directory outside the image's venv.

**Build time, via a derived image.** Bake extra plugins into your own image on
top of this one — the reproducible path for a fixed roster:

```dockerfile
FROM docker.io/tai42/tai:latest
# The base image ends on USER tai over a root-owned venv, so become root to
# install, then drop back to the non-root runtime user. Use `python -m pip`
# (the venv interpreter is first on PATH; a bare `pip` would be the base
# image's system pip and install outside the venv, where the server never
# looks). The base image sets PIP_CONSTRAINT/UV_CONSTRAINT to the version of
# every package it holds, so this install is held to them: an incompatible
# plugin is refused loudly by the resolver, never installed by moving a package
# of the image.
USER root
RUN python -m pip install tai42-channel-slack tai42-storage-s3
USER tai
```

The base image sets `PIP_CONSTRAINT`/`UV_CONSTRAINT` to a constraints file,
`/opt/tai/constraints.txt`, with the version of every package it holds: the
`tai42-*` packages and the third-party ones, which are the versions the platform
is tested on. Any `python -m pip install` — here, or run by hand in a container —
that would move one of them is refused by the resolver, which names the
constraint, so a plugin's dependency closure must accept the versions the image
holds. After a manual or derived-image install, run `python -m pip check` to
confirm the environment is consistent.

Then reference the added plugins from your `manifest.yml`.

### Persistence

A real deployment gives the server three writable, persistent mounts, each
located by an env var the skeleton reads:

| What | Env var | Default | Why it must persist |
|---|---|---|---|
| Plugins directory | `TAI_PLUGINS_DIR` | set by the image to `/app/plugins` (a writable, tai-owned directory the image creates) | Where the installed plugins' environments are built; a packaged plugin's install is refused while it is unset. On a persistent disk the installs survive container recreation. The compose bundle mounts the `tai-plugins-data` named volume there. |
| Manifest file | `TAI_MANIFEST_PATH` (or `TAI_CONFIG_DIR_PATH` for the whole config dir) | `/app/manifest.yml` | Marketplace installs patch the manifest; losing it drops every runtime-added plugin's registration. |
| Local storage root | `STORAGE_LOCAL_ROOT_PATH` | set by the image to `/app/templates` (required: the provider refuses every call while it is unset) | Where the baked local storage provider keeps stored files; the compose bundle mounts the `tai-storage-local-data` named volume there. |

The plugins directory and the manifest work together: the directory keeps the installed
**code**, the manifest keeps its **registration**. Persist only one and a
recreated container boots with the halves out of sync; drop the storage root and
it loses its stored files.

### Sandbox (optional)

The sandbox runs agent code in an isolated per-session workspace. It is **off by
default** — baking a provider does not turn it on; a deployment enables it by
naming a provider in the manifest (`sandbox_module`) and wiring that provider's
connection env. The provider is a scalar single-instance holder, so a deployment
picks **exactly one** of two mutually exclusive modes:

- **Container mode (`sandbox_module: tai42_sandbox_docker`).** Each session is an
  isolated container created by a sandbox engine over an mTLS control API. The
  app talks only to the engine (`SANDBOX_DOCKER_HOST`) — never the docker socket,
  and the app pod keeps its hardened, non-root, read-only-rootfs posture. A
  session is an inner container of the rootless engine, on a bridge of its
  network tier; it is not on any deployment network and holds no control-API
  client cert. What a session reaches is the provider's packet filter, which the
  provider programs on the engine per tier. Every session reaches its resolver
  on port 53, the deployment's engine hosts and its own way hosts; beyond those,
  a `none` session reaches nothing; an `internal` session reaches the
  deployment's private subnets (`TAI_SANDBOX_INTERNAL_CIDRS`, which the compose
  file sets to the subnets `.env` gives its `default` and `sandbox-ctrl`
  networks, `TAI_DEFAULT_NETWORK_SUBNET` and `TAI_SANDBOX_CTRL_NETWORK_SUBNET`;
  each core stack on one host sets a pair of its own); an `egress` session
  reaches the public internet — every public address by default, or the list
  `TAI_SANDBOX_EGRESS_ALLOW` sets — with every private range dropped. The engine itself is the
  deployment's trusted infrastructure, on the deployment's network. Persistent
  workspaces are durable only when the engine's block store is provisioned (a
  named volume / PVC on node-independent storage); an ephemeral session leaves no
  durable footprint.
- **Host mode (`sandbox_module: tai42_sandbox_local.provider`).** No engine, no
  certs, no session image: the agent's code runs **on the host** of the
  serve/backend process, isolation `none`, each session in a user, network, mount
  and pid namespace of its own that enforces its network tier: it sees the host's
  filesystem as the provider's user reads it, but no other session's disks and only
  its own processes. The image carries the tools the provider runs (`unshare`,
  `nsenter`, `setpriv`, `pivot_root`, `ip`, `iptables-restore`, `ip6tables-restore` and
  `pasta`); the host allows unprivileged user namespaces; the
  [plugin page](https://docs.tai42.ai/plugins/tai42/sandbox-local#host-prerequisites)
  states the versions, the directory to make first and the options a container needs. A key's
  persistent disks are the host directories
  `<SANDBOX_LOCAL_ROOT>/tai-sbx.<workspace_key>.workspace` and `.home`, so
  `SANDBOX_LOCAL_ROOT` must resolve to provisioned, persistent storage (a volume / PVC
  mounted into serve+backend) for a persistent workspace to survive a restart or node
  move.

  In the Compose bundle, host mode needs a second file,
  `docker-compose.host-sandbox.yml`. Set this once in `compose/.env`, and every
  `docker compose` command in `compose/` reads both files; a command that names files
  with `-f` reads those alone:

  ```sh
  COMPOSE_FILE=docker-compose.yml:docker-compose.host-sandbox.yml
  ```

  The second file gives `serve` and `backend` the container options a session needs. **It makes the
  two containers less protected**: Docker's AppArmor profile is off, its masked `/proc`
  paths are open, more system calls are admitted and the containers get `/dev/net/tun`.
  Add it only when the manifest names the host provider. Without it a session is
  refused: `the local provider could not start the namespace holder: ...`.

  Running the coding agent in host mode is an **operator prerequisite**: the
  operator installs the coding runtime into the `python3` a session finds, the
  first on `SANDBOX_LOCAL_BASE_PATH` (default `/usr/local/bin:/usr/bin:/bin`), not
  on the server's own `PATH` — the `claude-agent-sdk` wheel, which bundles the
  Claude Code CLI, at the **same pinned SDK version** the session image carries
  (below), with `mcp==1.30.0` beside it; the agent refuses to start on any other
  SDK version. The base server image deliberately omits it to stay lean.

**Session ledger (both modes).** The sandbox keeps one ledger of its sessions on
Redis, read by every worker: `TAI_SANDBOX_REDIS_URL`, or the shared
`TAI_DEFAULT_REDIS_URL` when it is unset. The compose file sets
`TAI_SANDBOX_REDIS_URL` to the core redis; a deployment of its own must set one of
the two wherever a provider runs, or the app's start fails naming them. The
ledger's timeouts and the session bounds are admin settings of the `TAI_SANDBOX_`
group, each with a default: `TAI_SANDBOX_KEY_PREFIX` (the ledger keys' namespace,
read at start only), `TAI_SANDBOX_CREATE_TIMEOUT_SECONDS`,
`TAI_SANDBOX_PREPARE_TIMEOUT_SECONDS`, `TAI_SANDBOX_PREPARE_POLL_SECONDS`,
`TAI_SANDBOX_PREPARED_ENVIRONMENT_RETENTION_SECONDS`,
`TAI_SANDBOX_EXEC_OUTPUT_MAX_BYTES`, `TAI_SANDBOX_PUT_FILE_MAX_BYTES`,
`TAI_SANDBOX_FILE_TRANSFER_TIMEOUT_SECONDS` and `TAI_SANDBOX_EGRESS_ALLOW`;
`compose/.env.example` lists their defaults.

**Host prerequisite (container mode, builtin engine).** The engine
(`docker:28-dind-rootless`) runs a **rootless** docker-in-docker daemon:
rootlesskit must create an unprivileged Linux user namespace for it. On a host
with AppArmor **enforcing** the Ubuntu 23.10+/24.04 hardening
`kernel.apparmor_restrict_unprivileged_userns=1`, that userns creation is
**denied** (verified on real runners) — the engine container exits (1) ~2s after
start with `[rootlesskit:parent] error: failed to start the child: fork/exec
/proc/self/exe: operation not permitted` and container isolation is unavailable.
To run the rootless engine there, permit unprivileged user namespaces on the host:
`sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0` (persist it under
`/etc/sysctl.d/` for reboots). The daemon still runs fully rootless — this only
relaxes a host-level userns restriction. If you cannot change the host, point
`SANDBOX_DOCKER_HOST` at an **external** engine host that allows it (a `tcp://`
endpoint over mTLS). The host provider (`tai42_sandbox_local.provider`) needs the
same relaxation: it makes a user namespace per session.

**Sandbox images (container mode).** The images a session runs in ship on the
release lane, each multi-arch, SBOM- and provenance-attested, trivy-gated before
push, and cosign-keyless-signed:

| Image | Carries | Wired by |
|---|---|---|
| `docker.io/tai42/tai-sandbox-claude-code` (mirror `ghcr.io/tai42ai/tai-sandbox-claude-code`) | `claude-agent-sdk` + its bundled `claude` CLI, `mcp`, `git`, `curl`, `node` and `npm` (no engine code, no credentials) | `TAI_AGENTS_CLAUDE_BASE_IMAGE` |
| `docker.io/tai42/tai-sandbox-mcp` (mirror `ghcr.io/tai42ai/tai-sandbox-mcp`) | Python with `uv` (`uvx`), Node.js with `npm` (`npx`) (no MCP server, no platform code, no credentials) | `CONNECTORS_COMMAND_IMAGE` |

The release lane also publishes the sandbox images to Oracle Cloud's registry
(OCIR) when the repository sets the Actions variable `OCIR_IMAGE_PREFIX`
(`<region>.ocir.io/<namespace>/<path>`) and the secrets `OCI_NAMESPACE`,
`OCI_USERNAME` and `OCI_AUTH_TOKEN`: the same tags, signed the same way, under
`<OCIR_IMAGE_PREFIX>/tai-sandbox-claude-code` and
`<OCIR_IMAGE_PREFIX>/tai-sandbox-mcp`.

They are **consumed by digest, never by a bare tag** — every reference is the
`…@sha256:…` form, and the intended pull posture is cosign signature
verification:

```sh
# In config/.env (or saved from the admin UI) — pin the exact digest, not a moving tag:
TAI_AGENTS_CLAUDE_BASE_IMAGE=docker.io/tai42/tai-sandbox-claude-code@sha256:<digest>
CONNECTORS_COMMAND_IMAGE=docker.io/tai42/tai-sandbox-mcp@sha256:<digest>
```

The claude session image serves the agents plugin's coding agent. The platform image
carries that plugin, and the `TAI_AGENTS_CLAUDE_*` settings are its own.

The claude session image carries the SDK with `mcp` beside it, the SDK's bundled
`claude` binary, and `git`, `curl`, `node` and `npm` from the base's Debian
release, on the non-root user `sandbox` whose home is `/home/sandbox`, and
**nothing consumer-specific**: no engine code (the agent writes its engine into
the session's home at every start, so one published digest serves every plugin
version that pins the same SDK) and no credentials — the model credential is
placed in the session's home before every turn, never baked: the person's
connection when they have one, else the deployment's credential, the one setting
`TAI_AGENTS_CLAUDE_DEPLOYMENT_CREDENTIAL` (an object `{way, fields}`). In this
repository the **SDK pin has one source**:
`docker/sandbox-images/claude-code/requirements.txt`. The agents plugin pins
the SDK to the same version and refuses to start its engine on any other, and
host mode installs that same version on the host.

The command image runs the MCP servers of command connectors, on the non-root
user `sandbox` whose home is `/home/sandbox`. `uvx <package>` or
`npx -y <package>` fetches its package into the session's home at the server's
first start. A server that needs more than the image holds needs another command
image, named in the same setting; that image keeps the home `/home/sandbox`.
Container mode offers no command server while `CONNECTORS_COMMAND_IMAGE` is
unset; host mode does not read the image: the command and its launcher are the
host's own, found on `SANDBOX_LOCAL_BASE_PATH`.

## Upgrading

Read the release notes first: they say which of these ways the release needs. The platform's
own notes are the [releases](https://github.com/tai42ai/tai42/releases) of the packages whose
versions moved in `docker/pypi-requirements.txt`. Compose shown; the same steps apply to any runner.

- [Upgrade in place](#upgrade-in-place) keeps your data. Most releases take this way.
- [Start on a new server](https://docs.tai42.ai/self-hosted/upgrades#steps-a-release-can-ask-for) is for
  a release whose server does not start on an older database. You export on the old version and import
  on the new server, and the old server stays until you have checked the new one.
- [Start again with empty databases](#start-again-with-empty-databases) is for such a release too, where
  you do not need the old data: it deletes it.

### Upgrade in place

**Back up first.** The [upgrade guide](https://docs.tai42.ai/self-hosted/upgrades) has the backup, which
stops the whole stack and copies all of its data, and the way back to the release that made it.

Move this checkout to the new release's tag, `vX.Y.Z`, and set `TAI_VERSION=X.Y.Z` in `.env`. Then:

```sh
cd compose
# 1. Pull the new image and stop the app services.
docker compose pull
docker compose stop serve backend metrics

# 2. Apply the pending migrations, then rebuild the installed plugins for the new image.
docker compose run --rm db-migrate
docker compose run --rm --no-deps serve marketplace rebuild

# 3. Start the new image, with the --profile options you started with before `up`.
docker compose up -d

# 4. Once serve is healthy (`docker compose ps`), move every marketplace-installed plugin to its
#    newest compatible version, and check them.
docker compose exec serve tai marketplace upgrade --all
docker compose exec serve tai marketplace installed
```

A network's subnet changes only when Compose creates the network: when the
`.env` subnet keys (`TAI_DEFAULT_NETWORK_SUBNET`, `TAI_SANDBOX_CTRL_NETWORK_SUBNET`)
are first set or changed, set them in `.env`, then, before the commands above,
remove the stack in `compose/` with every profile enabled (volumes are kept), so
the networks are recreated on them. A plain `docker compose down` leaves a
profile's containers running and the networks they sit on in place.

```sh
COMPOSE_PROFILES="$(docker compose config --profiles | paste -sd, -)" docker compose down
```

**Why the plugins are rebuilt.** The plugins directory and the manifest are on
persistent mounts (see [Persistence](#persistence)), so the installed plugins
carry over. They were built against the old image, and the server refuses to
start on an environment that does not match the image it runs. `tai marketplace
rebuild` builds each one that does not match again, and prints one row per
environment.

**A plugin the new release does not support.** The rebuild leaves out a plugin
whose `tai42-contract` range excludes the new contract and prints `left out` with
the reason. While the manifest still names it, the server **refuses to start**:
the process exits naming the module, its kind and the reason. Before step 3, remove
the plugin and run the rebuild again; once the server runs, install a version that fits:

```sh
docker compose run --rm --no-deps serve marketplace uninstall <namespace>/<name> --offline
docker compose run --rm --no-deps serve marketplace rebuild
```

`tai marketplace upgrade --all` moves every installed plugin to its newest
version compatible with the running core and reports one outcome per plugin
(`upgraded` / `up-to-date` / `no-compatible-version` / `failed`). Every running
container loads the upgraded plugins in place, with no restart. The exception: a
dependency with compiled code, or one the image also provides, and a plugin's
modules outside its manifest rows where its own package is kept, stay as loaded
until the process restarts; the log names what was kept.

### Start again with empty databases

This deletes the databases, the stored files, the installed plugins and the sandboxes' disks. `.env`,
`config/` and a separate Langfuse stack stay. An older backup may not restore into the new release,
so first copy out what you will need to create again.

1. Remove the stack with its volumes, while the checkout is still on the old release:

   ```sh
   cd compose
   COMPOSE_PROFILES="$(docker compose config --profiles | paste -sd, -)" docker compose down --volumes
   ```

2. Move this checkout to the new release's tag, `vX.Y.Z`: an older compose file may set what the new
   platform refuses. Set `TAI_VERSION=X.Y.Z` in `.env`, so every later `up` starts it too.
3. Make the changes to `.env` and `config/` that the release notes name.
4. Take out every plugin you installed from the marketplace: its code is gone, and the server does
   not start while a setting names it. Set these back to the image's own until you have installed
   the plugin again:
   - in `config/manifest.yml`, remove the plugin's entries; a `storage_module` that names one goes
     back to `tai42_storage_local`;
   - in `.env`, `TAI_BACKEND_MODULE` goes back to `tai42_backend_arq`;
   - in `config/.env`, take the plugin's provider (such as `accounts-postgres`) out of
     `ACCESS_CONTROL_AUTH_PROVIDERS`, and remove the line if no other is left. With the auth gate
     on, the manifest's `lifecycle_modules` must name `tai42_identity_redis.redis_api_key_provider`.
5. Start the new release. Put the `--profile` options you started with before `up`, as in
   `docker compose --profile minio up -d`:

   ```sh
   docker compose pull
   docker compose up -d
   ```

6. With the auth gate on, create the owner again as in [First run](#first-run); the old keys no
   longer work. Then install your plugins again and put their settings back.

## Building locally

Release builds pull `tai42-*` from PyPI and fetch tai-studio at the commit SHA
recorded in `docker/STUDIO_REF`, and take the `E2E_REF` build-arg — the
tai42-e2e suite tag in `docker/E2E_REF`, which the image records as its
`ai.tai42.e2e.ref` label (see [Labels](#labels)); a release build refuses an
empty one. A dev build runs no suite, so its label is empty. It instead uses
your local checkouts:
the `tai42/` monorepo (platform members at `core/{contract,kit,cli,skeleton}` +
`plugins/*`) and the `tai-studio` repo, both cloned beside this one. Because the
siblings context is the directory holding those checkouts — which may hold
untracked secrets — the dev build MUST run on a LOCAL builder only:

```sh
docker buildx build -f docker/Dockerfile \
  --build-context siblings=/path/to/checkouts \
  --build-arg SOURCE=local \
  --load -t docker.io/tai42/tai:latest .
```

The release build runs only when the pinned `tai42-contract` version lies inside
the contract range the pinned tai-studio commit declares.
`scripts/check_image_alignment.py` gates the release workflow on it: it reads the
`tai42-contract` pin from `docker/pypi-requirements.txt` and the supported
contract range the studio commit in `docker/STUDIO_REF` declares (its
`_SPEC["contract"]` marketplace-registry entry), and fails the release loudly —
naming the version, the range and the commit, no image published — when the pin
falls outside the range. CI runs the same check on every pull request, so a pin
and a studio ref outside each other's range never reach `main`. Both inputs are
kept current by `.github/workflows/refresh-image-inputs.yml`: every platform
release and every studio release recomputes the pins and the studio ref together
from the newest release tags of both repositories
(`scripts/refresh_image_inputs.py`) and proposes them as one pull request, so a
platform release and the studio release that supports it merge as one change.
The same refresh keeps `docker/E2E_REF` on the newest stable tai42-e2e release
tag, and the alignment check also fails when that tag is not one the monorepo
serves.

The version of every third-party package comes from `docker/pypi-constraints.txt`,
the export of the monorepo's `uv.lock` at the release that holds every pinned
version (`scripts/export_lock_constraints.py`), so the image runs the versions
the platform's tests ran on. The export names the monorepo's own packages too, so
pins of another release than the list's do not resolve. The same refresh writes
it in the same pull request; a third-party version is changed in the monorepo's
lock, never here. CI resolves the pins under it and fails when the built image
holds any other version. A dev
build takes the versions from the `uv.lock` of the local `tai42/` checkout.

Before a release pushes an arch of the platform image, the e2e gate
(`.github/actions/e2e-gate`) runs the suite the image's label names against the
scanned image on that arch's native runner; a failed test, or a run in which no
test ran (`scripts/check_e2e_gate_report.py`), stops the push. CI runs the same
gate on the amd64 smoke image of every pull request that builds one (a pull
request that only bumps versions builds no image).

A release can also wait on a build in another repository before it publishes
any image or the GitHub Release: the downstream build gate
(`.github/workflows/downstream-gate.yml`). It runs when the repository sets the
Actions variable `DOWNSTREAM_BUILD_REPO` (`<owner>/<repo>`), with
`DOWNSTREAM_BUILD_WORKFLOW` (the workflow file) and `DOWNSTREAM_BUILD_REF` (the
branch to run it from), and the secret `DOWNSTREAM_BUILD_TOKEN` in an
environment named `downstream-build`, a token that may dispatch and read runs
in that repository. The release then dispatches that workflow with the inputs
`request_id`, `ref`, `base_digest` (the amd64 platform image digest) and
`version` (the release tag), and publishes only when that run's job named
`build` succeeds. The build workflow sets its `run-name` to
`build <request_id>`, which is how the gate finds the run, and must never
cancel a pending dispatched run: a concurrency group keeps one pending run by
default, unless it sets `queue: max`. Without the variable the gate is skipped
and the release publishes without it.

To build and run the whole stack from source, layer the
`docker-compose.local.yml` override on the base compose — it adds the same
`SOURCE=local` build to every app service, so `up --build` builds the image from
your local checkouts and starts the stack against it. It takes the same
`.env` + `config/` the quickstart below needs:

```sh
cd compose
cp .env.example .env                 # fill POSTGRES_PASSWORD etc.
mkdir -p config && cp manifest.example.yml config/manifest.yml && cp app.env.example config/.env
TAI_VERSION=local docker compose \
  -f docker-compose.yml -f docker-compose.local.yml up -d --build
```

The `siblings` build context defaults to the directory holding those checkouts
(`../..`); override it with `TAI_SIBLINGS`. Because that context may hold
untracked secrets, run this on a LOCAL builder only — never CI or a shared
registry.

## Repository layout

```
docker/Dockerfile      multi-stage image (SOURCE=local | pypi)
docker/STUDIO_REF      tai-studio commit SHA the release image builds from
docker/E2E_REF         tai42-e2e suite tag the e2e gate runs; the image's ai.tai42.e2e.ref label
compose/               Docker Compose bundle (core stack + profiles)
compose/langfuse/      standalone Langfuse 4 stack (optional monitoring)
.github/actions/       the composite actions of the workflows (the e2e gate, the update test, …)
.github/workflows/     release + CI
```

The Compose bundle needs Docker Compose 2.20 or newer — the first release with the `required: false` dependency field the stack uses.

Compose quickstart: in `compose/`, copy `.env.example` to `.env` and fill the
required values (the stack refuses to start while any required secret is
unset); create the config dir — `mkdir -p config && cp manifest.example.yml
config/manifest.yml && cp app.env.example config/.env`; then
`docker compose up -d`. The app writes the settings it saves back into `config/`, so at every `up` the one-shot
`config-init` hands that directory, and the host sandboxes' volume, to the image's
user (uid 1000) before serve, backend and metrics start; reading or editing those files by hand on the host
afterwards takes that uid. Optional
profiles: `--profile celery` (RabbitMQ broker), `--profile minio` (S3
storage), `--profile monitoring`
(the OpenTelemetry collector serve and backend export monitoring records to). The `celery` and
`minio` profiles drive the celery backend and S3 storage plugins, which are not
in the minimal image — add them via a derived image or a marketplace install
first. Langfuse 4 runs as its own stack from `compose/langfuse/` and likewise
needs the monitoring plugin added. Its `langfuse-web` joins the core stack's
`<project>_monitoring` network (`tai_monitoring` by default; `TAI_CORE_PROJECT` in
`compose/langfuse/.env` names the core project), so bring the core stack up first;
serve, backend and the `monitoring` profile's collector then reach it at
`http://langfuse-web:3000`. The network is scoped to one core stack: with several on
one host, run one Langfuse stack per core stack, each under its own `-p` and
`LANGFUSE_WEB_PORT`. Set that address as `LANGFUSE_HOST` twice: in `config/.env`
with `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` (the plugin's reads), and in
`.env` with `OTEL_COLLECTOR_LANGFUSE_AUTH` (the collector's sends). The core stack
owns the network: if it was taken `down` and up again while `langfuse-web` was
stopped, that container refuses to start (`network … not found`); bring it back with
`docker compose -f compose/langfuse/docker-compose.yml up -d --force-recreate langfuse-web`.
Moving from a Langfuse 3.x stack: stop it and remove its volumes
(`docker compose -f compose/langfuse/docker-compose.yml down --volumes`), then start
this one. Nothing recorded under 3.x is carried over.

### Service healthchecks

Each long-running app service in `compose/docker-compose.yml` carries its own
healthcheck in place of the image's `:8000/health` one: `serve` probes
`:8000/health`, `metrics` probes `:8012/metrics`, and `backend` runs
`tai42-backend-probe`, which passes while the worker loop's liveness file
promises a pass that is not overdue past `TAI_BACKEND_LIVENESS_GRACE`. The probe
reads the container environment only, so a `TAI_BACKEND_LIVENESS_*` setting goes
in the `backend` service's `environment:`, never in `config/.env`. The health
state drives `depends_on: condition: service_healthy`, `docker compose up --wait`
and `docker compose ps`; Compose does not restart an unhealthy container.

### Deployment settings and admin settings

A setting whose value is in the container environment when the app starts
belongs to the deployment. On boot and on every reload that value wins over any
copy the app has stored, the admin UI shows the setting locked, and the app
refuses a save that sets it. In this bundle that covers every key of the shared
`x-tai-app-env` anchor in `compose/docker-compose.yml` and of each app service's
own `environment:` entries that is set to a non-empty value, and the ENV the
image sets; a key the compose file leaves empty (such as an unset
`${SANDBOX_DOCKER_HOST:-}`) is not the deployment's. A key set in only one
service's `environment:` is still the deployment's for every service: no service
applies a stored copy of it, and a service the compose file does not give the
value runs its default. Change one by editing the compose file (or the `.env` it
substitutes from) and recreating the containers.

Every other setting is the admin's: the app stores it in `config/.env`, and the
admin changes it through the app (the UI or the API). A setting an admin should
edit from the UI must therefore not be set in the compose file.

### Recycle and graceful shutdown

Some settings cannot change in-process: each declares that a change needs a
fresh process (its `recycle` reload class, for example
`JQ_COMPILED_CACHE_BYTES` or a plugin field declared `"reload": "recycle"`).
The bus URLs and the config mode are never saved through the app at all: in this
bundle the compose file sets them, so they change only by editing it and
recreating the containers. A saved change that touches a recycle-class setting
runs an orchestrated rolling **recycle**: the process drains its current work
and exits cleanly, and its supervisor starts it again, which loads the new
settings. The app needs a supervisor that restarts it on exit; without one, a
recycled process stays stopped and the recycle reports it as stopped. Two
things in `compose/docker-compose.yml` make that safe:

- **`restart: unless-stopped`** on `serve`, `backend` and `metrics` is the
  supervisor: Compose starts each process again when it exits.
- **`stop_grace_period: 300s`** on `serve` and `backend` gives each `>=` its
  in-flight drain budget (uvicorn request drain; arq `job_completion_wait` /
  celery warm-drain) before Compose sends SIGKILL, so a recycle or a plain
  `docker compose stop` never severs live work.

## Self-hosting docs

Transport, environment, and config-provider guidance for running a server for
real lives in the [deploy guide](https://docs.tai42.ai/guides/deploy).

## License

Apache-2.0. See [LICENSE](./LICENSE).
