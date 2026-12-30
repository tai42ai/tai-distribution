#!/usr/bin/env python3
"""What the bundle gives host sandboxes (``tai42_sandbox_local.provider``), read from the rendered stack.

- The sandbox volume, root-owned when Docker makes it, is handed to the image's user before serve and
  backend start.
- ``docker-compose.host-sandbox.yml`` gives serve and backend the container options a session's
  namespaces need, and changes nothing else.

Run: python compose/tests/host_sandbox.py   (needs docker compose).
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

COMPOSE_DIR = pathlib.Path(__file__).resolve().parent.parent
BASE = "docker-compose.yml"
HOST_SANDBOX = "docker-compose.host-sandbox.yml"
SANDBOX_VOLUME = "tai-sandbox-local-data"
APP_SERVICES = ("serve", "backend")
SECCOMP_PROFILE = "seccomp/host-sandbox.json"
OPTIONS = {
    "security_opt": [f"seccomp={SECCOMP_PROFILE}", "apparmor=unconfined", "systempaths=unconfined"],
    "devices": [{"source": "/dev/net/tun", "target": "/dev/net/tun", "permissions": "rwm"}],
}
NAMESPACE_CALLS = {"unshare", "clone", "setns", "mount", "umount2", "pivot_root"}


def render(*files: str) -> dict:
    """The stack with every profile on, as Compose resolves it from the example ``.env``."""
    command = ["docker", "compose", "--env-file", ".env.example", "--profile", "*"]
    for file in files:
        command += ["-f", file]
    result = subprocess.run(
        [*command, "config", "--format", "json"],
        cwd=COMPOSE_DIR,
        env={**os.environ, "POSTGRES_PASSWORD": "unused"},
        stdout=subprocess.PIPE,
        check=True,
    )
    return json.loads(result.stdout)


def volume_target(service: dict) -> str | None:
    return next((mount["target"] for mount in service["volumes"] if mount["source"] == SANDBOX_VOLUME), None)


def check_volume_owner(services: dict) -> None:
    init = services["config-init"]
    target = volume_target(init)
    assert target, f"config-init does not mount {SANDBOX_VOLUME}, so it stays root's"
    assert init["user"] == "0:0", "config-init must run as root to hand a directory over"
    script = init["entrypoint"][-1]
    assert f"chown tai:tai {target}" in script, f"config-init does not hand {target} to the image's user: {script}"
    for name in APP_SERVICES:
        service = services[name]
        root = service["environment"]["SANDBOX_LOCAL_ROOT"]
        assert volume_target(service) == root, f"{name} does not mount {SANDBOX_VOLUME} at {root}"
        condition = service["depends_on"]["config-init"]["condition"]
        assert condition == "service_completed_successfully", f"{name} does not wait for config-init: {condition}"


def check_options(base: dict, host_sandbox: dict) -> None:
    expected = json.loads(json.dumps(base))
    for name in APP_SERVICES:
        assert not OPTIONS.keys() & base["services"][name].keys(), f"{BASE} alone loosens {name}'s container"
        expected["services"][name].update(OPTIONS)
    assert host_sandbox == expected, f"{HOST_SANDBOX} must give {APP_SERVICES} {OPTIONS} and change nothing else"


def check_seccomp_profile() -> None:
    profile = json.loads((COMPOSE_DIR / SECCOMP_PROFILE).read_text())
    assert profile["defaultAction"] == "SCMP_ACT_ERRNO", "the profile must deny every call it does not name"
    admitted = {
        call
        for rule in profile["syscalls"]
        if rule["action"] == "SCMP_ACT_ALLOW" and not any(rule.get(key) for key in ("args", "includes", "excludes"))
        for call in rule["names"]
    }
    assert admitted >= NAMESPACE_CALLS, f"the profile does not admit {sorted(NAMESPACE_CALLS - admitted)}"


def main() -> int:
    base = render(BASE)
    check_volume_owner(base["services"])
    check_options(base, render(BASE, HOST_SANDBOX))
    check_seccomp_profile()
    print(f"OK: {SANDBOX_VOLUME} is the image user's; {HOST_SANDBOX} reaches {' and '.join(APP_SERVICES)} alone")
    return 0


if __name__ == "__main__":
    sys.exit(main())
