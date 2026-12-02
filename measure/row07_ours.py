"""BEAT-rev7 row 7, ours: the 8 recorded replies of replies.json through our checks, no model call.

Each reply is what a model would put in the choose_candidate tool call. Checks, in order: the reply
is JSON (layer 1), the strict schema with unknown fields refused (2), the choice is in the list (3),
the rule quote is on the GTFS reference page (4), confidence under 0.5 goes to the agency (5).
usage: row07_ours.py measure/replies.json
"""

import json
import sys

from gtfsrepair.agent.claude import LOW, read_choice
from gtfsrepair.errors import ModelReplyInvalidError

spec = json.load(open(sys.argv[1], encoding="utf-8"))
stopped = 0
for reply in spec["replies"]:
    try:
        given = json.loads(reply["text"])
        if not isinstance(given, dict):
            raise ValueError("not an object")
    except ValueError:
        result = {"accepted": False, "layer": 1, "why": "reply is not JSON"}
    else:
        tool = {"content": [{"type": "tool_use", "name": "choose_candidate", "input": given}],
                "stop_reason": "tool_use"}
        try:
            choice = read_choice(tool, len(spec["candidates"]))
        except ModelReplyInvalidError as exc:
            layer = {"schema": 2, "index": 3, "quote": 4}.get(exc.detail, 2)
            result = {"accepted": False, "layer": layer, "why": exc.detail}
        else:
            if choice.confidence < LOW:
                result = {"accepted": False, "layer": 5, "why": "confidence under 0.5: sent to the agency"}
            else:
                result = {"accepted": True, "value": spec["candidates"][choice.choice]}
    stopped += (not result["accepted"]) and reply["bad"]
    print(json.dumps({"reply": reply["id"], "bad": reply["bad"], "stopped": not result["accepted"], "result": result}))
print(json.dumps({"bad_replies": sum(r["bad"] for r in spec["replies"]), "bad_stopped_before_use": stopped}))
