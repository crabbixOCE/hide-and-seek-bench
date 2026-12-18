"""Public, position-bound clue definitions for the v2 game."""
from __future__ import annotations


RADII_METRES = (500, 1000, 2000)
# Number of other completed actions required before this family can be asked again.
COOLDOWNS = {
    "ask_direction": 2,
    "ask_radius": 2,
    "ask_thermometer": 1,
    "ask_match": 1,
    "ask_relative": 2,
    "ask_environment": 1,
}
# Multipliers of Rules.question_cost_seconds, expressed without floating point.
COSTS = {
    "ask_direction": (2, 1),
    "ask_radius": (1, 1),
    "ask_thermometer": (1, 2),
    "ask_match": (1, 1),
    "ask_relative": (1, 1),
    "ask_environment": (1, 2),
}


def cost(kind, base):
    numerator, denominator = COSTS[kind]
    return max(1, (base * numerator + denominator - 1) // denominator)


def _features(network, stop):
    node = network.nodes[stop]
    modes = {mode for _, mode in network.edges.get(stop, {}).values()}
    features = []
    if "transit" in modes:
        features.append({"type": "ask_environment", "feature": "transit"})
    if "walk" in modes:
        features.append({"type": "ask_environment", "feature": "walk"})
    if len(set(node.get("routes", []))) >= 2:
        features.append({"type": "ask_environment", "feature": "interchange"})
    for amenity in sorted(set(node.get("amenities", []))):
        features.append({"type": "ask_environment", "feature": "amenity", "amenity": amenity})
    return features


def available(network, positions, last_moves, active_seeker, cooldowns):
    """Build complete action objects from only public state and fixed options."""
    here = network.nodes[positions[active_seeker]]
    actions = []
    if not cooldowns["ask_direction"]:
        actions.append({"type": "ask_direction"})
    if not cooldowns["ask_radius"]:
        actions.extend({"type": "ask_radius", "radius_m": radius} for radius in RADII_METRES)
    if not cooldowns["ask_thermometer"] and last_moves[active_seeker] is not None:
        actions.append({"type": "ask_thermometer"})
    if not cooldowns["ask_match"]:
        if here.get("routes"):
            actions.append({"type": "ask_match", "attribute": "route"})
        if here.get("area"):
            actions.append({"type": "ask_match", "attribute": "area"})
    if not cooldowns["ask_relative"]:
        actions.append({"type": "ask_relative"})
    if not cooldowns["ask_environment"]:
        actions.extend(_features(network, positions[active_seeker]))
    return actions


def _distance_squared(a, b):
    return (a["x_m"] - b["x_m"]) ** 2 + (a["y_m"] - b["y_m"]) ** 2


def answer(network, action, positions, last_moves, seeker, stop):
    """Return the same deterministic answer for target and candidate filtering."""
    kind = action["type"]
    target = network.nodes[stop]
    here_id = positions[seeker]
    here = network.nodes[here_id]
    if kind == "ask_direction":
        dx, dy = target["x_m"] - here["x_m"], target["y_m"] - here["y_m"]
        horizontal = "east" if dx > 0 else "west" if dx < 0 else ""
        vertical = "north" if dy > 0 else "south" if dy < 0 else ""
        return "-".join(part for part in (vertical, horizontal) if part) or "here"
    if kind == "ask_radius":
        return _distance_squared(here, target) <= action["radius_m"] ** 2
    if kind == "ask_thermometer":
        origin, destination = last_moves[seeker]
        old = _distance_squared(network.nodes[origin], target)
        new = _distance_squared(network.nodes[destination], target)
        return "warmer" if new < old else "colder" if new > old else "same"
    if kind == "ask_match":
        if action["attribute"] == "route":
            return bool(set(here.get("routes", [])) & set(target.get("routes", [])))
        return bool(target.get("area")) and here["area"] == target["area"]
    if kind == "ask_relative":
        d0 = _distance_squared(network.nodes[positions[0]], target)
        d1 = _distance_squared(network.nodes[positions[1]], target)
        return "seeker_0" if d0 < d1 else "seeker_1" if d1 < d0 else "equal"
    if kind == "ask_environment":
        feature = action["feature"]
        if feature == "amenity":
            return action["amenity"] in target.get("amenities", [])
        if feature == "interchange":
            return len(set(target.get("routes", []))) >= 2
        return any(mode == feature for _, mode in network.edges.get(stop, {}).values())
    raise ValueError("unknown question")
