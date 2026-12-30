# `reject` in the output hook delays a local `connect()` by one second

Status: undocumented. The cause is in TCP, not in nftables. The symptom was
reported in 2018 for iptables.

## Summary

    chain output {
      type filter hook output priority filter; policy accept;
      tcp dport 7000 reject
    }

A program on the same machine that connects to port 7000 gets "connection
refused", but only after about one second. `reject with tcp reset` has no delay.

IPv4 and IPv6 differ for non-blocking sockets: over IPv4 the program sees the
error at once, over IPv6 after one second. This can look like an IPv6 problem,
but a blocking `connect()` is slow over both.

## Expected

"A reject statement tries to send back an error packet in response to the matched
packet" (nft(8), REJECT STATEMENT). The program gets the error at once.

## Actual

Reproduced. Kernel 6.18.64, nft 1.1.3, 4 of 4 runs. Output of one run, 3
connections per line:

    reject                 blocking      IPv4  ECONNREFUSED  ms:  1019.1  1024.0  1023.8  LockDroppedIcmps +3
    reject                 blocking      IPv6  ECONNREFUSED  ms:  1023.6  1024.1  1023.8  LockDroppedIcmps +3
    reject                 non-blocking  IPv4  ECONNREFUSED  ms:     0.1     0.0     0.0  LockDroppedIcmps +3
    reject                 non-blocking  IPv6  ECONNREFUSED  ms:  1023.0  1023.9  1023.8  LockDroppedIcmps +3
    reject with tcp reset  blocking      IPv4  ECONNREFUSED  ms:     0.1     0.0     0.0  LockDroppedIcmps +0
    reject with tcp reset  blocking      IPv6  ECONNREFUSED  ms:     0.0     0.0     0.0  LockDroppedIcmps +0
    reject with tcp reset  non-blocking  IPv4  ECONNREFUSED  ms:     0.0     0.0     0.0  LockDroppedIcmps +0
    reject with tcp reset  non-blocking  IPv6  ECONNREFUSED  ms:     0.0     0.0     0.0  LockDroppedIcmps +0
    REPRODUCED: a blocking connect() waits for the first retransmission

Kernel 7.3.11, 2 of 2 runs: the same pattern.

## Reproduction

    python3 reproduce.py

## Cause

From reading the source. The counter `LockDroppedIcmps` fits it.

The delay:

1. The rule answers the SYN with an ICMP error. That error arrives while the
   program is still inside of `connect()` and holds the socket.
2. TCP then only takes a note, "WRITE_ONCE(sk->sk_err_soft, err);", instead of
   ending the connection attempt
   ([tcp_ipv4.c L660](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/ipv4/tcp_ipv4.c#L660),
   [tcp_ipv6.c L548](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/ipv6/tcp_ipv6.c#L548)).
3. After one second, TCP sends the SYN again. It is rejected again. Now nobody
   holds the socket and the error ends the attempt.

A TCP reset is a TCP packet. If the socket is held, such a packet waits in the
backlog and is handled right after
([tcp_ipv4.c L2309](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/ipv4/tcp_ipv4.c#L2309)).

The difference between IPv4 and IPv6:

- IPv4 always puts the ICMP error into the error queue of the socket
  ([tcp_ipv4.c L655](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/ipv4/tcp_ipv4.c#L655)).
  A non-empty queue wakes up `poll()`
  ([tcp.c L636](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/ipv4/tcp.c#L636)),
  and `SO_ERROR` returns the note from step 2
  ([sock.c L1842](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/core/sock.c#L1842)).
- IPv6 does so only if the program asked for it: "if (!inet6_test_bit(RECVERR6,
  sk))"
  ([datagram.c L323](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/ipv6/datagram.c#L323)).

IPv4 may be the one that is wrong here. The commit that added both calls says
"applications need to set IP_RECVERR/IPV6_RECVERR option to enable this feature"
([45af29ca761c](https://github.com/torvalds/linux/commit/45af29ca761c275e350cca659856bc56f1035ef9)).
The test does not set that option.

## Workaround

    meta l4proto tcp reject with tcp reset
    reject

## Impact

No security impact. Programs that try several blocked addresses in a row can
become slow.

## Reported before

Yes, for iptables `REJECT --reject-with icmp-port-unreachable`, in January 2018
on the netfilter user list: "it takes around 1 second for the reply to come"
([message](https://marc.info/?l=netfilter&m=151687990516929)). The thread names
the TCP reset workaround, but not the cause. No report of the difference between
IPv4 and IPv6 was found.
