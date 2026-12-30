#!/usr/bin/python3 -Bsu

## AI-Assisted

"""
Replace a 'policy drop' table in one nft transaction while UDP packets arrive.

Every ruleset used here drops all packets, so none may ever arrive.
Runs in its own user and network namespace.

Exit code: 0 reproduced, 1 not reproduced, 2 could not run.
"""

import os
import signal
import socket
import subprocess
import sys
import time

PORT = 7777
SECONDS = 6

CHAIN = "type filter hook input priority filter; policy drop;"
POLICY_ONLY = f"table inet t {{\n chain input {{\n {CHAIN}\n }}\n}}\n"
WITH_RULE = f"table inet t {{\n chain input {{\n {CHAIN}\n drop\n }}\n}}\n"

## Each case: the transactions that are loaded in turns.
CASES = {
    "no reload (control)": [],
    "delete + create, policy drop": ["delete table inet t\n" + POLICY_ONLY],
    "flush ruleset + create, policy drop": ["flush ruleset\n" + POLICY_ONLY],
    "delete + create, policy drop + drop rule": ["delete table inet t\n" + WITH_RULE],
    "flush, chain kept, policy drop": ["flush table inet t\n" + POLICY_ONLY],
    "create new name, then delete old": [
        POLICY_ONLY.replace("inet t ", "inet u ") + "delete table inet t\n",
        POLICY_ONLY + "delete table inet u\n",
    ],
}
BUGGY = ("delete + create, policy drop", "flush ruleset + create, policy drop")


def nft(ruleset: str) -> None:
    """Load a ruleset in one transaction."""
    subprocess.run(["nft", "--file", "-"], input=ruleset, text=True, check=True)


def start_sender() -> int:
    """Start a process that sends without a pause. Returns its PID."""
    parent = os.getpid()
    pid = os.fork()
    if pid:
        return pid
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ## Ends by itself if the script is killed.
    while os.getppid() == parent:
        sock.sendto(b"x", ("127.0.0.1", PORT))
    os._exit(1)


def stop_sender(pid: int) -> None:
    """Stop the sender. It must still have been running."""
    os.kill(pid, signal.SIGKILL)
    if os.waitpid(pid, 0)[1] != signal.SIGKILL:
        raise OSError("the sender failed")


def drain(sock: socket.socket) -> int:
    """Count the packets that wait in the socket."""
    count = 0
    while True:
        try:
            sock.recv(1)
        except BlockingIOError:
            return count
        count += 1


def measure(transactions: list[str], receiver: socket.socket) -> tuple[int, int]:
    """Reload for a while. Returns the number of reloads and of arrived packets."""
    nft("flush ruleset\n" + POLICY_ONLY)
    drain(receiver)
    reloads = arrived = 0
    sender = start_sender()
    try:
        end = time.monotonic() + SECONDS
        ## An even number of steps: ends with the table that the next case expects.
        while time.monotonic() < end:
            for transaction in transactions:
                nft(transaction)
                reloads += 1
            if not transactions:
                time.sleep(0.1)
            arrived += drain(receiver)
    finally:
        stop_sender(sender)
    return reloads, arrived + drain(receiver)


def main() -> int:
    """Run all cases."""
    subprocess.run(["ip", "link", "set", "dev", "lo", "up"], check=True)
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", PORT))
    receiver.setblocking(False)

    ## Proof that the sender works and that an open firewall lets packets in.
    sender = start_sender()
    time.sleep(0.2)
    stop_sender(sender)
    if not drain(receiver):
        print("CANNOT RUN: no packet arrives without a firewall")
        return 2

    results = {}
    for name, transactions in CASES.items():
        reloads, results[name] = measure(transactions, receiver)
        print(f"{name:42} reloads {reloads:5}   packets that got through {results[name]:6}")

    if results["no reload (control)"]:
        print("CANNOT RUN: the control case is not tight")
        return 2
    if any(results[name] for name in BUGGY):
        print("REPRODUCED: packets passed although old and new ruleset drop everything")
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
