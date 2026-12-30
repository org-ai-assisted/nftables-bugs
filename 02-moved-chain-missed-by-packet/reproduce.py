#!/usr/bin/python3 -Bsu

## AI-Assisted

"""
Move a drop chain to an earlier priority in one nft transaction.

Another chain runs between the new and the old position. A packet that is
inside of it during the transaction has passed the new chain too early and
reaches the old chain too late. Old and new chain have an explicit 'drop'
rule, so no packet may ever arrive.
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
SECONDS = 8

TABLE = """
table inet {name} {{
  chain input {{
    type filter hook input priority {priority}; policy drop;
    drop
  }}
}}
"""
LATE = TABLE.format(name="t", priority="filter")
EARLY = TABLE.format(name="t", priority="filter - 20")
EARLY_OTHER_NAME = TABLE.format(name="u", priority="filter - 20")
## Runs between 'filter - 20' and 'filter'.
MIDDLE = """
table inet middle {
  chain input {
    type filter hook input priority filter - 10; policy accept;
  }
}
"""
## Never matches: the test sets no mark.
MIDDLE_RULE = "add rule inet middle input meta mark 1 drop\n"
DELETE = "delete table inet t\n"

## Each case: rules in the middle chain, transactions that are loaded in turns.
CASES = {
    "move, middle chain 5000 rules": (5000, [DELETE + EARLY, DELETE + LATE]),
    "move, middle chain 100 rules": (100, [DELETE + EARLY, DELETE + LATE]),
    "same place, middle chain 5000 rules": (5000, [DELETE + LATE]),
    "move in two transactions, 5000 rules": (
        5000,
        [EARLY_OTHER_NAME, DELETE, LATE, "delete table inet u\n"],
    ),
}


def nft(ruleset: str) -> None:
    """Load a ruleset in one transaction."""
    subprocess.run(["nft", "--file", "-"], input=ruleset, text=True, check=True)


def start_sender() -> int:
    """Start a process that sends without a pause. Returns its PID."""
    pid = os.fork()
    if pid:
        return pid
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    while True:
        sock.sendto(b"x", ("127.0.0.1", PORT))


def drain(sock: socket.socket) -> int:
    """Count the packets that wait in the socket."""
    count = 0
    while True:
        try:
            sock.recv(1)
        except BlockingIOError:
            return count
        count += 1


def measure(rules: int, transactions: list[str], receiver: socket.socket) -> tuple[int, int]:
    """Reload for a while. Returns the number of transactions and of arrived packets."""
    nft("flush ruleset\n" + LATE + MIDDLE + MIDDLE_RULE * rules)
    drain(receiver)
    count = arrived = 0
    sender = start_sender()
    try:
        end = time.monotonic() + SECONDS
        while time.monotonic() < end:
            for transaction in transactions:
                nft(transaction)
                count += 1
            arrived += drain(receiver)
    finally:
        os.kill(sender, signal.SIGKILL)
        os.waitpid(sender, 0)
    return count, arrived + drain(receiver)


def main() -> int:
    """Run all cases."""
    subprocess.run(["ip", "link", "set", "dev", "lo", "up"], check=True)
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", PORT))
    receiver.setblocking(False)

    results = []
    for name, (rules, transactions) in CASES.items():
        count, arrived = measure(rules, transactions, receiver)
        results.append(arrived)
        print(f"{name:37} transactions {count:5}   packets that got through {arrived:5}")

    if results[2]:
        print("CANNOT RUN: the control case is not tight")
        return 2
    if results[0] or results[1]:
        print("REPRODUCED: packets passed although old and new ruleset drop everything")
        return 0
    print("NOT REPRODUCED")
    return 1


if __name__ == "__main__":
    os.environ["PATH"] += ":/usr/sbin:/sbin"
    if sys.argv[1:] != ["--inside"]:
        os.execvp(
            "unshare",
            ["unshare", "--user", "--map-root-user", "--net", "--",
             sys.executable, "-Bsu", os.path.abspath(__file__), "--inside"],
        )
    try:
        sys.exit(main())
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"CANNOT RUN: {error}")
        sys.exit(2)
