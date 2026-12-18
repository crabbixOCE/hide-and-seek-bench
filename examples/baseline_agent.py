"""JSONL agent example. Input contains only public map and observation."""
import json
import sys

from transit_seek.agents import baseline_action
from transit_seek.game import Network

for line in sys.stdin:
    request = json.loads(line)
    network = Network(request["network"])
    action = baseline_action(network, request["observation"], policy="info")
    print(json.dumps(action), flush=True)
