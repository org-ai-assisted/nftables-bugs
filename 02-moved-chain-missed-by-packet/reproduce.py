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
MIDDLE = """
table inet middle {{
  chain input {{
    type filter hook input priority {priority}; policy accept;
  }}
}}
"""
## Runs between 'filter - 20' and 'filter'.
BETWEEN = MIDDLE.format(priority="filter - 10")
SAME_PRIORITY = MIDDLE.format(priority="filter")
## Never matches: the test sets no mark.
MIDDLE_RULE = "add rule inet middle input meta mark 1 drop\n"
DELETE = "delete table inet t\n"
## Loaded again after each swap, to run before the drop chain again.
MIDDLE_AGAIN = "delete table inet middle\n" + SAME_PRIORITY + MIDDLE_RULE * 5000

## Each case: middle chain, number of its rules, transactions that are loaded in turns.
CASES = {
    "move, middle chain 5000 rules": (BETWEEN, 5000, [DELETE + EARLY, DELETE + LATE]),
    "move, middle chain 100 rules": (BETWEEN, 100, [DELETE + EARLY, DELETE + LATE]),
    "same priority as the middle chain": (SAME_PRIORITY, 5000, [DELETE + LATE, MIDDLE_AGAIN]),
    "no chain in between": (BETWEEN, 5000, [DELETE + LATE]),
    "move in two transactions, 5000 rules": (
        BETWEEN,
        5000,
        [EARLY_OTHER_NAME, DELETE, LATE, "delete table inet u\n"],
    ),
}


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


def measure(middle: str, rules: int, transactions: list[str],
            receiver: socket.socket) -> tuple[int, int]:
    """Reload for a while. Returns the number of transactions and of arrived packets."""
    nft("flush ruleset\n" + LATE + middle + MIDDLE_RULE * rules)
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
        stop_sender(sender)
    return count, arrived + drain(receiver)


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

    results = []
    for name, (middle, rules, transactions) in CASES.items():
        count, arrived = measure(middle, rules, transactions, receiver)
        results.append(arrived)
        print(f"{name:37} transactions {count:5}   packets that got through {arrived:5}")

    if results[4]:
        print("CANNOT RUN: the control case is not tight")
        return 2
    if any(results[:3]):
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
