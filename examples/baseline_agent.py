"""A persistent v2 seeker using the built-in information policy."""
import json
import sys

from transit_seek.agents import baseline_action
from transit_seek.game import Network


network = None
for line in sys.stdin:
    request = json.loads(line)
    if "network" in request:
        network = Network(request["network"])
    if network is None or request["role"] != "seeker" or request["phase"] != "turn":
        raise ValueError("expected a seeker turn after receiving the public network")
    action = baseline_action(network, request["observation"], policy="info")
    print(json.dumps(action), flush=True)
