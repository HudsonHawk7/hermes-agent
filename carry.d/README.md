# Carry ledger fragments

Each pull request adds one new file in this directory. Do not edit the
table in `CARRY.md`, and do not edit a fragment another open pull request
added.

Name the file `t_<card>.md` when the work has a card id. If that name is
already taken, use `t_<card>-<11-char-sha>.md`. A branch name is fine too:
replace each `/` with `__`.

One row per line, same three columns as the ledger:

    | abcdef12345 | one-line what | notes. Card t_example. |

Leave out an `order` comment. Those comments keep the migrated rows in
their old order. CI sorts a new fragment after them, by the commit that
added the file.

`scripts/rebuild_carry_ledger.py` rebuilds the table. Do not commit that
rebuild. CI commits it on `force/carry` after the fragment merges.
