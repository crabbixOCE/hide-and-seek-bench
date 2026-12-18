"""Example hider: choose a stop far from the nearer seeker in map distance."""
import json
import sys

for line in sys.stdin:
    request = json.loads(line)
    nodes = {node["id"]: node for node in request["network"]["nodes"]}
    starts = [nodes[s] for s in request["observation"]["positions"]]

    def nearest_squared(sid):
        node = nodes[sid]
        return min((node["x_m"] - start["x_m"]) ** 2 + (node["y_m"] - start["y_m"]) ** 2 for start in starts)

    stop = min(request["observation"]["legal_hiding_stops"], key=lambda sid: (-nearest_squared(sid), sid))
    print(json.dumps({"type": "hide", "stop": stop}), flush=True)
