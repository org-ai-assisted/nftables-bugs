# Replacing a `policy drop` table in one transaction lets packets through

Status: undocumented, probably a bug.

## Summary

Old and new ruleset drop everything. The swap is one transaction:

    delete table inet t
    table inet t {
      chain input {
        type filter hook input priority filter; policy drop;
      }
    }

Packets still get through during the swap. The same happens with
`flush ruleset` at the top of the file.

## Expected

Every packet meets the old or the new ruleset. The nftables test
`atomic_replace.sh` states that goal, for a chain that is flushed and has a
drop rule: "check that no filtered packets make it through, i.e. that the 'old
chain' doesn't disappear before new one is active"
([patch](https://lore.kernel.org/netfilter-devel/20250303193829.570630-1-fw@strlen.de/)).
It does not cover this case.

nft(8) promises less: a failed transaction is undone, and transactions do not
mix. It does not mention this gap.

## Actual

Reproduced. Kernel 6.18.64, nft 1.1.3, 4 of 4 runs. Output of run 2:

    no reload (control)                        reloads     0   packets that got through      0
    delete + create, policy drop               reloads   145   packets that got through   1357
    flush ruleset + create, policy drop        reloads   121   packets that got through    315
    delete + create, policy drop + drop rule   reloads   147   packets that got through      0
    flush, chain kept, policy drop             reloads   140   packets that got through      0
    create new name, then delete old           reloads   138   packets that got through      0
    REPRODUCED: packets passed although old and new ruleset drop everything

Over the 4 runs: 158 to 20194 packets for `delete table`, 315 to 20151 for
`flush ruleset`, 0 for all other cases. The test sends without a pause, so these
numbers are not typical for normal traffic.

Kernel 7.3.11, 2 of 2 runs: 66 and 62 packets for `delete table`, 64 for
`flush ruleset` (measured in one of the runs), 0 for all other cases.

## Reproduction

    python3 reproduce.py

## Cause

From reading the source. The measurements fit it.

1. A new base chain starts with an open policy:
   "basechain->policy = NF_ACCEPT;"
   ([nf_tables_api.c L2764](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/nf_tables_api.c#L2764)).
2. The commit first makes the new rules active: "Start new generation,
   rules_gen_X now in use."
   ([L11108](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/nf_tables_api.c#L11108)).
3. Then it works through the commands in their order. `delete` comes first and
   removes the old chain
   ([L11165](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/nf_tables_api.c#L11165)).
4. Only after that, the new chain gets its drop policy
   ([L11148](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/nf_tables_api.c#L11148)).

Between 3 and 4, only the new chain is left and its policy is still accept.

The delay is intended, its effect on a replacement is not mentioned: "We defer
the drop policy until the transaction has been finalized."
([L10241](https://github.com/torvalds/linux/blob/f69035c81d74357401522b7e4275fa6d7f482a85/net/netfilter/nf_tables_api.c#L10241)).
It came with commit
[66293c46c931](https://github.com/torvalds/linux/commit/66293c46c9314d2b3e80be829a48fed17a848146)
(2019), because an early drop policy "causes all traffic to get blocked until the
transaction completes or is aborted".

## Workaround

Any one of these closed the gap in the test:

- End the chain with a `drop` rule. Rules become active in step 2.
- Use `flush table` instead of `delete table`. The chain and its policy stay.
  Read [04](../04-reload-keeps-policy-and-elements/) first.
- Create the new table under another name, then delete the old one, in the same
  transaction. The new policy is then applied before the old chain goes away.

The first and the third delete a chain, so they still have the smaller gap of
[02](../02-moved-chain-missed-by-packet/) if another chain has the same priority.

## Impact

A short gap at each reload, for packets that only the policy would drop. A
packet that gets in can reach a local service or create a conntrack entry that a
later `ct state established accept` rule matches (not tested).

## Reported before

Not found, see [where we searched](../README.md#what-undocumented-means-here).
