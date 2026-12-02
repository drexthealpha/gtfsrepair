"""BEAT-rev7 row 3, ours: the same 5 x 10 x 0.2 s pipeline, each chunk a checkpointed node.

Every chunk runs through gtfsrepair's NodeRunner and LocalLedger (src/gtfsrepair/orchestrator/
checkpoint.py); a resumed run loads stored chunks instead of running them again.
usage: ours_pipeline.py <store folder> <start|resume> <log file>
"""

import sys
import time
from pathlib import Path

from gtfsrepair.orchestrator.checkpoint import LocalLedger, NodeOutput, NodeRunner
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database

root, mode, log = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
blobs = BlobStore(root / "blobs")
nodes = NodeRunner("j1", LocalLedger(Database(root / "a.db"), blobs), blobs)


def chunk(node: int, part: int) -> NodeOutput:
    time.sleep(0.2)
    with open(log, "a", encoding="utf-8") as sink:
        sink.write(f"{mode} n{node} c{part}\n")
    return NodeOutput({"chunk": f"n{node}c{part}"})


for node in range(1, 6):
    for part in range(10):
        nodes.run(0, f"n{node}c{part}", lambda node=node, part=part: chunk(node, part))
print("done")
