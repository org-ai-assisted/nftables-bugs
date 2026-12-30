# A packet can miss both the old and the new chain

Status: undocumented.

## Summary

One transaction replaces a drop chain by another drop chain. The new chain runs
earlier than the old one, and another base chain runs in between. A packet that
is inside of that middle chain during the transaction can pass, although both
rulesets have an explicit `drop` rule.

This happens in two ways:

- The new chain has an earlier priority.
- The priority stays the same, and the middle chain has that priority too. The
  kernel puts a new chain in front of all chains with the same priority.

## Expected

Every packet meets the old or the new drop rule.

## Actual

Reproduced. Kernel 6.18.64, nft 1.1.3. Output of one run:

    move, middle chain 5000 rules         transactions   154   packets that got through    15
    move, middle chain 100 rules          transactions   180   packets that got through     1
    same priority as the middle chain     transactions   106   packets that got through    16
    no chain in between                   transactions   181   packets that got through     0
    move in two transactions, 5000 rules  transactions   332   packets that got through     0
    REPRODUCED: packets passed although old and new ruleset drop everything

- Earlier priority, middle chain of 5000 rules: 5 to 29 packets per run.
- Same priority, 5000 rules: 8 to 16 packets in 4 of 4 runs.
- Earlier priority, 100 rules: 0 or 1 packet per run.
- Half of the moves go back to the later priority. By the source, only a move to
  the earlier priority can leak.

Kernel 7.3.11, 2 of 2 runs: 21 and 1 packets with 5000 rules, 0 and 2 with 100
rules. The case with the same priority was not run on that kernel.

The long middle chain only makes the race easier to hit.

## Reproduction

    python3 reproduce.py

The script loads 5000 rules in one transaction. If nft says "Message too long",
raise the limit on the host first:

    sudo sysctl net.core.wmem_max=2097152

It works with 1048576, but not with 212992 or 425984.

## Cause

From reading the source. The measurements fit it.

1. The packet reaches the new chain before the commit. Its rules are not active
   yet and its policy is still accept, see
   [01](../01-policy-drop-applied-late/).
2. The packet is in the middle chain. The transaction commits and removes the
   old chain. A removed hook accepts:
   "Therefore replace the to-be-removed hook with a dummy hook."
   ([core.c L471](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/core.c#L471)),
   "WRITE_ONCE(old->hooks[i].hook, accept_all);"
   ([L483](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/core.c#L483)).
3. The packet reaches the place of the old chain and is accepted.

Each chain looks up the active generation on its own:
"bool genbit = READ_ONCE(net->nft.gencursor);"
([nf_tables_core.c L259](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/nf_tables_core.c#L259)).
So one packet can see the old generation in one chain and the new one in the
next.

A new chain is put in front of the first chain whose priority is not lower
([core.c L147](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/core.c#L147)).
So with the same priority, every chain that was loaded after the old one runs
between the new and the old one.

Without a chain in between, the test found no gap. A much smaller window remains
by the source, not reproduced.

By the same logic, moving a drop rule to an earlier hook, for example from input
to prerouting, should have the same gap. Not tested.

## Workaround

- If the priority stays the same: `flush table` and keep the chain.
- To move a chain: load the new chain first, delete the old one in a second
  transaction. 0 packets in the test.

## Impact

Low for a single reload: the window is about as long as a packet needs for the
chains in between. But it needs nothing unusual, only `delete table` or
`flush ruleset` in the file and a second table that uses the same priority.

## Reported before

Not found, see [where we searched](../README.md#what-undocumented-means-here).
