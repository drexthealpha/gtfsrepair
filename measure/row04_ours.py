"""BEAT-rev7 row 4, ours: the 8 fixed failures of fault_server.py through our Claude call path.

The Anthropic SDK (retries off) is pointed at the fault server; gtfsrepair's call_with_retries and
classify_claude do the retries and turn each failure into one typed error with a sentence and a
next step. No real key and no real call: the key is a dummy string and every request is local.
usage: row04_ours.py <port> <case,case,...>
"""

import json
import os
import sys
import time

from gtfsrepair.agent.caller import classify_claude
from gtfsrepair.agent.live import LiveCaller
from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.http.client import call_with_retries

port, cases = int(sys.argv[1]), sys.argv[2].split(",")
REQUEST = {"model": "m", "max_tokens": 8, "messages": [{"role": "user", "content": "hi"}]}
os.environ["ANTHROPIC_API_KEY"] = "test-not-a-key"
for case in cases:
    base = "http://127.0.0.1:1" if case == "crefused" else f"http://127.0.0.1:{port}/{case}"
    os.environ["ANTHROPIC_BASE_URL"] = base
    started = time.perf_counter()
    try:
        reply = call_with_retries(lambda: LiveCaller().send(REQUEST), classify_claude)
        outcome, shown = "success", reply["content"][0]["text"]
    except GtfsRepairError as exc:
        outcome, shown = type(exc).__name__, f"{exc.user_message} {exc.next_step}"
    seconds = round(time.perf_counter() - started, 2)
    print(json.dumps({"case": case, "outcome": outcome, "seconds": seconds, "message_shown": shown}))
    sys.stdout.flush()
