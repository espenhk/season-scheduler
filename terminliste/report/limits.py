"""The report page's size ceiling: a sanity check against runaway growth, not a budget.

The owner set the byte limits (#215) and, on 28 Dec 2026, the node limit (#234). The largest
count then was 19,055 (the 2027 page with four solvers and the published list, combined list,
every tab opened).
"""

MAX_BYTES = 5_000_000
MAX_GZIP_BYTES = 900_000
MAX_NODES = 25_000
