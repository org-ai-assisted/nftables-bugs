# `flush table` keeps chain policies and set elements

Status: background, not a bug. `flush table` is a workaround for
[01](../01-policy-drop-applied-late/). This is what to know before using it.

## Summary

`flush table` deletes rules only. A reload that starts with it inherits:

- **The policy.** A chain that is declared again without a policy keeps the old
  one, `drop` or `accept`.
- **Set elements.** Old elements stay and the new ones are added. An address that
  was removed from an allow list in the file is still allowed.
- **Chains.** A chain that the new file no longer has stays, without rules but
  with its policy.
- Maps, named counters and flowtables, see
  [03](../03-offloaded-flow-survives-drop/).

A chain that is declared again with another priority or hook makes the whole
transaction fail. The old ruleset then stays.

## Documented?

- Policy: not found. nft(8) says "Supported policy values are accept (which is
  the default) or drop". The default applies to new chains only.
- Set elements: nft(8) says only "Flush all chains and rules of the specified
  table". According to web search results, the nftables wiki does mention that
  sets are not flushed.

## Actual

Reproduced. Kernel 6.18.64 and 7.3.11, nft 1.1.3, 4 and 2 runs, all of them. The
new ruleset has only the element 192.0.2.99 and names no policy:

    ruleset after the reload:
    table inet t {
    	set allowed {
    		type ipv4_addr
    		elements = { 192.0.2.1, 192.0.2.99 }
    	}

    	chain input {
    		type filter hook input priority filter; policy drop;
    		ip saddr @allowed accept
    	}
    }

    KEPT: 'policy drop', the new ruleset names no policy
    KEPT: element 192.0.2.1, the new ruleset does not have it
    REFUSED: another priority for the same chain
    /dev/stdin:4:5-46: Error: Chain "input" already exists in table inet 't' with different declaration

## Reproduction

    bash reproduce.sh

## Cause

From reading the source: for an existing chain, a missing policy is stored as "no
change", "nft_trans_chain_policy(trans) = -1;"
([nf_tables_api.c L3102](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/nf_tables_api.c#L3102)).
The commit then changes the policy only for accept or drop
([L10280](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/nf_tables_api.c#L10280)).

## Advice

- Always write the policy.
- Delete chains that are no longer used.
- Declare each set, then `flush set`, then add its elements.
- Delete flowtables, see [03](../03-offloaded-flow-survives-drop/).

The [main README](../README.md#short-advice-for-reloads) has an example file.
