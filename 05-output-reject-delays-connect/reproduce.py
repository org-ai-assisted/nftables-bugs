#!/usr/bin/python3 -Bsu

## AI-Assisted

"""
Time connect() to a TCP port that a rule in the output hook rejects.

Runs in its own user and network namespace.

Exit code: 0 reproduced, 1 not reproduced, 2 could not run.
"""

import errno
import os
import select
import socket
import subprocess
import sys
import time

PORT = 7000
RUNS = 3
TARGETS = {"IPv4": (socket.AF_INET, "127.0.0.1"), "IPv6": (socket.AF_INET6, "::1")}
RULESET = """
flush ruleset
table inet t {{
  chain output {{
    type filter hook output priority filter; policy accept;
    tcp dport {port} counter {verdict}
  }}
}}
"""


def dropped_icmps() -> int:
    """ICMP errors that TCP met while a program held the socket."""
    with open("/proc/net/netstat", encoding="ascii") as file:
        lines = [line.split() for line in file]
    for names, values in zip(lines[::2], lines[1::2]):
        if "LockDroppedIcmps" in names:
            return int(values[names.index("LockDroppedIcmps")])
    raise OSError("no LockDroppedIcmps in /proc/net/netstat")


def connect(family: int, address: str, blocking: bool) -> tuple[str, float]:
    """Returns the error of a connection attempt and the seconds until the program sees it."""
    with socket.socket(family) as sock:
        sock.setblocking(blocking)
        start = time.monotonic()
        error = sock.connect_ex((address, PORT))
        if error == errno.EINPROGRESS:
            poll = select.poll()
            poll.register(sock, select.POLLOUT)
            poll.poll(5000)
            error = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        return errno.errorcode.get(error, str(error)), time.monotonic() - start


def main() -> int:
    """Run all cases."""
    subprocess.run(["ip", "link", "set", "dev", "lo", "up"], check=True)
    ## The fastest run counts: a busy machine can delay a single run.
    fastest = {}
    for verdict in ("reject", "reject with tcp reset"):
        ruleset = RULESET.format(port=PORT, verdict=verdict)
        subprocess.run(["nft", "--file", "-"], input=ruleset, text=True, check=True)
        for blocking in (True, False):
            for name, (family, address) in TARGETS.items():
                before = dropped_icmps()
                results = [connect(family, address, blocking) for _ in range(RUNS)]
                errors = ",".join(sorted({error for error, _ in results}))
                if errors != "ECONNREFUSED":
                    print(f"CANNOT RUN: {name}: {errors} instead of ECONNREFUSED")
                    return 2
                fastest[(verdict, blocking, name)] = min(seconds for _, seconds in results)
                times = " ".join(f"{seconds * 1000:7.1f}" for _, seconds in results)
                print(f"{verdict:21}  {'blocking' if blocking else 'non-blocking':12}  {name}"
                      f"  {errors}  ms: {times}  LockDroppedIcmps +{dropped_icmps() - before}")

    if any(fastest[("reject with tcp reset", blocking, name)] > 0.5
           for blocking in (True, False) for name in TARGETS):
        print("CANNOT RUN: even 'reject with tcp reset' is slow here")
        return 2
    if all(fastest[("reject", True, name)] > 0.5 for name in TARGETS):
        print("REPRODUCED: a blocking connect() waits for the first retransmission")
        return 0
    print("NOT REPRODUCED")
    return 1


if __name__ == "__main__":
    os.environ["PATH"] += ":/usr/sbin:/sbin"
    try:
        if sys.argv[1:] != ["--inside"]:
            unshare = ["unshare", "--user", "--map-root-user", "--net", "--"]
            subprocess.run([*unshare, "true"], check=True)
            os.execvp("unshare", [*unshare, sys.executable, "-Bsu", os.path.abspath(__file__), "--inside"])
        sys.exit(main())
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"CANNOT RUN: {error}")
        sys.exit(2)
