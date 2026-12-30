# An offloaded flow continues past a ruleset that drops everything

Status: undocumented. Reported on netfilter-devel in 2022.

## Summary

A router offloads a flow with `flow add @f`. Then it loads:

    flush table inet t
    table inet t {
      chain forward {
        type filter hook forward priority filter; policy drop;
        counter drop
      }
    }

The flow continues. `flush table` keeps the flowtable and its entries, even if
the new ruleset does not mention the flowtable.

## Expected

After a reload to "drop everything", nothing is forwarded.

That offloaded packets skip the forward chain is documented: "packets to bypass
the classic forwarding path" (nft(8), FLOWTABLES). That the entries survive
`flush table` is not. nft(8) says only: "Flush all chains and rules of the
specified table."

## Actual

Reproduced. Kernel 6.18.64, nft 1.1.3, 4 of 4 runs. Software offload, UDP over
IPv4. Hardware offload was not tested. Output of one run:

    flush table                      old flow:  972 of  972 answers,   new flow:  0 of 20 answers
    table inet t {
    	flowtable f {
    		hook ingress priority filter
    		devices = { to_client, to_server }
    	}

    	chain forward {
    		type filter hook forward priority filter; policy drop;
    		counter packets 20 bytes 580 drop
    	}
    }
    flush table, flow not offloaded  old flow:    0 of   20 answers,   new flow:  0 of 20 answers
    flush table + delete flowtable   old flow:    0 of   20 answers,   new flow:  0 of 20 answers
    delete table                     old flow:    0 of   20 answers,   new flow:  0 of 20 answers
    REPRODUCED: the offloaded flow continues past a ruleset that drops everything

- The old flow was used for 10 seconds after the reload and lost no packet.
- The 20 packets in the drop counter are those of the new flow.

Kernel 7.3.11, 2 of 2 runs: 900 of 900 and 860 of 860 answers, all other cases 0.

## Reproduction

    python3 reproduce.py

## Cause

From reading the source: without a chain name, the kernel's rule deletion walks
over the chains of the table and deletes their rules, nothing else
([nf_tables_api.c L4710](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/nf_tables_api.c#L4710)).
The entries of a flowtable are freed together with the flowtable
([nf_flow_table_core.c L799](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/nf_flow_table_core.c#L799)).

## Workaround

- Delete the flowtable in the same transaction, after `flush table`:
  `delete flowtable inet t f`.
- Or use `delete table`, with a `drop` rule at the end of the new chain, see
  [01](../01-policy-drop-applied-late/).
- For rules that must always apply, a maintainer suggested a chain that runs
  before the flowtable: "move your 'forward' chain to netdev/ingress using
  priority filter - 1"
  ([message](https://lore.kernel.org/netfilter-devel/Y1fd+DEPZ8xM2x5B@salvia/)).
  Not tested here.

## Impact

Blocking a host or closing a router by a reload with `flush table` does not stop
flows that are already offloaded.

## Reported before

Yes, in October 2022
([thread](https://lore.kernel.org/netfilter-devel/20221023171658.69761-1-michael.lilja@gmail.com/)):
"Adding new firewall rules also doesn't affect already offloaded flows."
A maintainer answered: "It should be also possible to notify the flowtable that
the ruleset has been updated."
([message](https://lore.kernel.org/netfilter-devel/Y1kQ9FhrwxCKIdoe@salvia/)).
On 7.3.11 the behavior is still the same.
