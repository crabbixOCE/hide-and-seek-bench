import json
from transit_seek.game import Network, Rules
from transit_seek.metrics import measure
from .run import CITIES, HERE


def report():
    report = {}
    for city, graph in CITIES.items():
        net = Network(
            json.loads((HERE.parents[1] / "datasets" / (graph + ".json")).read_text())
        )
        if city == "auckland":
            for family, rules in [
                ("terra_sol", Rules()),
                ("nine_hour", Rules(32400, 300, 300)),
            ]:
                for path in sorted((HERE.parent / family).glob("game-?.json")):
                    report[family + "/" + path.stem] = measure(
                        net, json.loads(path.read_text()), rules
                    )
        for path in sorted((HERE / city).glob("*/trace.json")):
            report[city + "/" + path.parent.name] = measure(
                net, json.loads(path.read_text())
            )
    return report


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
