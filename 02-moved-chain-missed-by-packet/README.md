# A packet can miss both the old and the new chain

Status: undocumented.

## Summary

One transaction replaces a drop chain by a drop chain with an earlier priority.
Another base chain runs between the two positions. A packet that is inside of
that middle chain during the transaction can pass, although both rulesets have an
explicit `drop` rule.

## Expected

Every packet meets the old or the new drop rule.

## Actual

Reproduced. Kernel 6.18.64, nft 1.1.3, 6 of 6 runs. Output of one run:

    move, middle chain 5000 rules         transactions   166   packets that got through    21
    move, middle chain 100 rules          transactions   186   packets that got through     1
    same place, middle chain 5000 rules   transactions   168   packets that got through     0
    move in two transactions, 5000 rules  transactions   304   packets that got through     0
    REPRODUCED: packets passed although old and new ruleset drop everything

- Middle chain of 5000 rules: 15 to 21 packets per run.
- Middle chain of 100 rules: 1 packet in one of the 6 runs, 0 in the others.
- Half of the moves go back to the later priority. By the source, only a move to
  the earlier priority can leak.

Kernel 7.3.11, 2 of 2 runs: 21 and 1 packets with 5000 rules, 0 and 2 with 100
rules, 0 in the other two cases.

The long middle chain only makes the race easier to hit.

## Reproduction

    python3 reproduce.py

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

A replacement at the **same** priority did not leak in the test. The new chain is
put directly in front of the old one
([core.c L147](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/core.c#L147)),
so there is no chain in between that a packet could be in. A much smaller window
between the two remains by the source, not reproduced.

By the same logic, moving a drop rule to an earlier hook, for example from input
to prerouting, should have the same gap. Not tested.

## Workaround

- Do not move a chain and delete the old one in the same transaction. Load the
  new chain first, delete the old one in a second transaction: 0 packets in the
  test.
- If the priority stays the same: `flush table` and keep the chain.

## Impact

Low. The window is about as long as a packet needs for the chains in between, and
it needs a reload that changes the priority.

## Reported before

Not found, see [where we searched](../README.md#what-undocumented-means-here).
