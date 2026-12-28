"""The report page's size ceiling: a sanity check against runaway growth, not a budget.

The owner set the byte limits (#215). The node limit reads the same way and was set on
28 Dec 2026 in the owner's absence, awaiting their confirmation (#223). The largest count then
was 12,976 (the 2027 page at the Pages setting, combined list, desktop, every tab opened).
"""

MAX_BYTES = 5_000_000
MAX_GZIP_BYTES = 900_000
MAX_NODES = 20_000
