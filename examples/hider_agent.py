"""A persistent v2 hider using the built-in hiding and card policies."""
import json
import sys

from transit_seek.agents import baseline_hide, baseline_hider_action
from transit_seek.game import Network


network = None
for line in sys.stdin:
    request = json.loads(line)
    if "network" in request:
        network = Network(request["network"])
    if network is None or request["role"] != "hider":
        raise ValueError("expected a hider request after receiving the public network")
    if request["phase"] == "hide":
        action = baseline_hide(network, request["observation"])
    elif request["phase"] == "turn":
        action = baseline_hider_action(network, request["observation"])
    else:
        raise ValueError("unknown hider phase")
    print(json.dumps(action), flush=True)
