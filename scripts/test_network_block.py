"""The unit run blocks calls off the host.

pytest-socket, turned on in the pytest options of ``pyproject.toml``, lets a test reach loopback only;
a connect of Python's socket to any other host fails at once instead of leaving the machine.
"""

from __future__ import annotations

import socket

import pytest
from pytest_socket import SocketConnectBlockedError


def test_a_connect_off_the_host_is_blocked() -> None:
    # 192.0.2.1 is TEST-NET-1 (RFC 5737), an address no host answers at. pytest-socket
    # warns as it blocks, so the warning is expected beside the error.
    with socket.socket() as sock:
        sock.settimeout(1)
        with pytest.warns(UserWarning, match="192.0.2.1"), pytest.raises(SocketConnectBlockedError):
            sock.connect(("192.0.2.1", 443))
