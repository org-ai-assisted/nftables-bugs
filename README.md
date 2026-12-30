# nftables-bugs

Undocumented nftables / nf_tables behavior, each with a small reproduction script.

| # | Claim | Status | Reported before |
|---|---|---|---|
| [01](01-policy-drop-applied-late/) | Replacing a `policy drop` table in one transaction lets packets through. | undocumented, probably a bug | not found |
| [02](02-moved-chain-missed-by-packet/) | A packet can miss both the old and the new chain when one transaction replaces a chain and another chain runs in between. | undocumented | not found |
| [03](03-offloaded-flow-survives-drop/) | An offloaded flow continues after `flush table` and a ruleset that drops everything. | undocumented | yes, 2022 |
| [04](04-reload-keeps-policy-and-elements/) | `flush table` keeps chain policies and set elements. | background for 01 and 03, partly documented | - |
| [05](05-output-reject-delays-connect/) | `reject` in the output hook delays a local `connect()` by one second. | undocumented, cause is in TCP, not in nftables | yes, 2018 |

Impact: 01 and 02 are short gaps during a reload, not a permanent bypass. 03
lasts as long as the flow does. Changing a ruleset needs `CAP_NET_ADMIN`, so
none of this lets an unprivileged user open a firewall.

## Short advice for reloads

- Do not rely on `policy drop` alone. End the chain with a `drop` rule (01).
- Keep the table: `flush table`, not `delete table` or `flush ruleset` (01, 02).
- To change a priority, load the new chain first and delete the old one in a
  second transaction (02).
- Then state the policy, flush the sets, delete the flowtables and the chains that
  are no longer used (03, 04).

As one file. It also loads if the table does not exist yet:

    add table inet t
    flush table inet t
    destroy flowtable inet t f
    add set inet t allowed { type ipv4_addr; }
    flush set inet t allowed
    table inet t {
      set allowed {
        type ipv4_addr
        elements = { 192.0.2.99 }
      }
      chain input {
        type filter hook input priority filter; policy drop;
        ip saddr @allowed accept
        drop
      }
    }

## Tested

All five reproduce on both kernels:

| Kernel | nft | Runs |
|---|---|---|
| 6.18.64, 2 CPUs | 1.1.3 (Debian 13) | at least 4 each |
| 7.3.11 (Debian package 7.3.11-1, cloud), QEMU without KVM, 2 CPUs | 1.1.3 | 2 each |

Source links point to mainline as of 2026-12-30, commit
`f69035c81d74357401522b7e4275fa6d7f482a85`. That commit was read, not run.

## Run

    python3 01-policy-drop-applied-late/reproduce.py
    bash 04-reload-keeps-policy-and-elements/reproduce.sh

- Needs nft, iproute2, util-linux, python3 and unprivileged user namespaces.
- 02 also needs a larger `net.core.wmem_max`, see
  [there](02-moved-chain-missed-by-packet/README.md#reproduction).
- Each script creates its own user and network namespace. The ruleset of the
  host is not touched.
- Each takes less than a minute.
- Exit code: 0 reproduced, 1 not reproduced, 2 could not run.
- 01 and 02 are races: the counts differ from run to run.

## What "undocumented" means here

Not found in:

- nft(8), nftables commit `c97331a380f5ab2615d608763252ca84ed15378f`
- the kernel's `Documentation/networking/nf_flowtable.rst` (for 03)
- messages of the kernel commits that are linked in each item
- the netfilter-devel archive, 2002 to 2026-12-30: search over subjects, full
  text of the messages that looked relevant
- the netfilter user list: keyword search
- web search

Not searched directly: bugzilla.netfilter.org and wiki.nftables.org. Both answer
automated requests with a bot check, so they were covered by web search only.

## License

CC0-1.0, see [COPYING](COPYING). Short quotes from other projects keep the license of
their source.

AI-Assisted.
