#!/usr/bin/python3 -Bsu

## AI-Assisted

"""
Reload a router to a ruleset that drops all forwarded packets.

A UDP flow through the router was offloaded to a flowtable before. Checks
whether it still gets answers after the reload.
Three network namespaces (client, router, server) inside of a user namespace.

Exit code: 0 reproduced, 1 not reproduced, 2 could not run.
"""

import os
import socket
import subprocess
import sys
import time

CLIENT = "10.1.0.2"
SERVER = "10.2.0.2"
PORT = 7000
ROUNDS = 20
LONG_SECONDS = 10

FLOWTABLE = "flowtable f { hook ingress priority filter; devices = { to_client, to_server }; }"
OFFLOAD = "meta l4proto udp flow add @f"
OPEN = """
flush ruleset
table inet t {{
  {flowtable}
  chain forward {{
    type filter hook forward priority filter; policy drop;
    {offload}
    meta l4proto udp counter accept
  }}
}}
"""
CLOSED = """
table inet t {
  chain forward {
    type filter hook forward priority filter; policy drop;
    counter drop
  }
}
"""

## Each case: is the flow offloaded, how does the reload begin.
CASES = {
    "flush table": (True, "flush table inet t\n"),
    "flush table, flow not offloaded": (False, "flush table inet t\n"),
    "flush table + delete flowtable": (
        True, "flush table inet t\ndelete flowtable inet t f\n"),
    "delete table": (True, "delete table inet t\n"),
}


def run(*command: str) -> None:
    """Run a command that must succeed."""
    subprocess.run(command, check=True)


def nft(ruleset: str) -> None:
    """Load a ruleset in one transaction."""
    subprocess.run(["nft", "--file", "-"], input=ruleset, text=True, check=True)


def forwarded() -> int:
    """Packets that passed the forward chain. An offloaded flow skips the chain."""
    ruleset = subprocess.check_output(["nft", "list", "ruleset"], text=True)
    return int(ruleset.split("counter packets ")[1].split()[0])


def serve() -> None:
    """Answer every packet. Ends by itself if the script is killed."""
    parent = os.getppid()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((SERVER, PORT))
    sock.settimeout(1)
    print("ready", flush=True)
    while os.getppid() == parent:
        try:
            data, peer = sock.recvfrom(16)
        except TimeoutError:
            continue
        sock.sendto(data, peer)


def ask(source_port: int, seconds: float) -> None:
    """Send requests, print 'ANSWERS REQUESTS'. 0 seconds: a fixed number of requests."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((CLIENT, source_port))
    sock.connect((SERVER, PORT))
    sock.settimeout(0.1)
    requests = answers = 0
    end = time.monotonic() + seconds
    while time.monotonic() < end if seconds else requests < ROUNDS:
        requests += 1
        try:
            sock.send(b"x")
            sock.recv(16)
            answers += 1
        except OSError:
            pass
        time.sleep(0.01)
    print(answers, requests)


def new_namespace(processes: list, peer: str, router: str, address: str) -> list[str]:
    """Add a machine behind the router. Returns the command to enter it."""
    own = os.stat("/proc/self/ns/net").st_ino
    holder = subprocess.Popen(["unshare", "--net", "--", "sleep", "120"])
    processes.append(holder)
    while os.stat(f"/proc/{holder.pid}/ns/net").st_ino == own:
        time.sleep(0.01)
    enter = ["nsenter", f"--net=/proc/{holder.pid}/ns/net", "--"]
    run("ip", "link", "add", peer, "type", "veth", "peer", "name", "eth0", "netns", str(holder.pid))
    run("ip", "address", "add", f"{router}/24", "dev", peer)
    run("ip", "link", "set", "dev", peer, "up")
    run(*enter, "ip", "address", "add", f"{address}/24", "dev", "eth0")
    run(*enter, "ip", "link", "set", "dev", "eth0", "up")
    run(*enter, "ip", "route", "add", "default", "via", router)
    return enter


def main() -> int:
    """Run all cases."""
    processes: list[subprocess.Popen] = []
    try:
        enter_client = new_namespace(processes, "to_client", "10.1.0.1", CLIENT)
        enter_server = new_namespace(processes, "to_server", "10.2.0.1", SERVER)
        with open("/proc/sys/net/ipv4/ip_forward", "w", encoding="ascii") as file:
            file.write("1")

        this = [sys.executable, "-Bsu", os.path.abspath(__file__)]
        echo = subprocess.Popen([*enter_server, *this, "serve"], stdout=subprocess.PIPE)
        processes.append(echo)
        assert echo.stdout is not None
        echo.stdout.readline()

        def answers(port: int, seconds: float = 0) -> tuple[int, int]:
            output = subprocess.check_output([*enter_client, *this, "ask", str(port), str(seconds)])
            got, sent = output.split()
            return int(got), int(sent)

        after = {}
        for number, (name, (offload, reload)) in enumerate(CASES.items()):
            port = 20000 + 10 * number
            nft(OPEN.format(flowtable=FLOWTABLE, offload=OFFLOAD if offload else ""))
            before, sent = answers(port)
            if before != sent:
                print(f"CANNOT RUN: {before} of {sent} answers before the reload")
                return 2
            if offload and forwarded() >= sent:
                print("CANNOT RUN: the flow was not offloaded")
                return 2
            nft(reload + CLOSED)
            after[name], sent = answers(port, LONG_SECONDS if name == "flush table" else 0)
            new, new_sent = answers(port + 1)
            print(f"{name:32} old flow: {after[name]:4} of {sent:4} answers,"
                  f"   new flow: {new:2} of {new_sent:2} answers", flush=True)
            if name == "flush table":
                run("nft", "list", "ruleset")
            if new:
                print("CANNOT RUN: the closed ruleset is not closed")
                return 2
    finally:
        for process in processes:
            process.kill()
            process.wait()

    if after["flush table, flow not offloaded"]:
        print("CANNOT RUN: a flow continues that is not offloaded")
        return 2
    if after["flush table"]:
        print("REPRODUCED: the offloaded flow continues past a ruleset that drops everything")
        return 0
    print("NOT REPRODUCED")
    return 1


if __name__ == "__main__":
    os.environ["PATH"] += ":/usr/sbin:/sbin"
    if sys.argv[1:2] == ["serve"]:
        serve()
        sys.exit(1)
    if sys.argv[1:2] == ["ask"]:
        ask(int(sys.argv[2]), float(sys.argv[3]))
        sys.exit(0)
    try:
        if sys.argv[1:] != ["--inside"]:
            unshare = ["unshare", "--user", "--map-root-user", "--net", "--"]
            subprocess.run([*unshare, "true"], check=True)
            os.execvp("unshare", [*unshare, sys.executable, "-Bsu", os.path.abspath(__file__), "--inside"])
        sys.exit(main())
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"CANNOT RUN: {error}")
        sys.exit(2)
