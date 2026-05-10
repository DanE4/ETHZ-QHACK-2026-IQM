from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone

from src.calibration import qubit_sort_key
from src.graphs import stabilizer_weights
from src.topology import build_adjacency, topology_edge_key
from src.project_types import LayoutCandidate, LogicalGraph, PhysicalTopology


DEFAULT_WEIGHTS = {
    "n": 1.0,
    "edge": 8.0,
    "readout": 3.0,
    "qnd": 0.25,
    "depth": 0.20,
    "mean_weight": 0.3,
    "max_weight": 0.4,
    "star": 25.0,
    "bad_edge": 1000.0,
    "expected_witness": 5.0,
    "readout_bias": 0.5,
    "decoherence": 2.0,
}

DEFAULT_CONSTRAINTS = {
    "min_cz_fidelity": 0.95,
    "min_readout_fidelity": 0.90,
    "allow_star": False,
    "require_qnd": False,
    "max_candidates_per_graph": 40,
    "max_embeddings_to_score": 2000,
    "search_beam_width": 4096,
    "max_extensions_per_graph": 250_000,
    "hard_filter_during_search": True,
    "include_rejected": False,
    "uncertainty_sigma": 1.0,
    "cz_layer_duration_seconds": 0.0,
    "oneq_layer_duration_seconds": 0.0,
    "measurement_duration_seconds": 0.0,
    "shots": 1024,
    "confidence_z": 1.96,
    "witness_threshold": None,
    "calibration_max_age_seconds": None,
    "reject_stale_calibration": False,
}


@dataclass(frozen=True)
class _PartialState:
    rank: float
    mapping: dict[int, str]
    used: frozenset[str]
    edge_cost: float
    readout_cost: float
    qnd_cost: float


def _logical_adjacency(graph: LogicalGraph) -> dict[int, set[int]]:
    adjacency = {node: set() for node in graph.nodes}
    for left, right in graph.edges:
        adjacency[left].add(right)
        adjacency[right].add(left)
    return adjacency


def _has_calibration(topology: PhysicalTopology) -> bool:
    return bool(topology.qubit_calibrations or topology.edge_calibrations)


def _parse_iso_timestamp(value: object) -> datetime | None:
    if not value:
        return None
    try:
        text = str(value).replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _calibration_age_seconds(topology: PhysicalTopology) -> float | None:
    ts = (
        topology.metadata.get("calibration_end_timestamp")
        or topology.metadata.get("calibration_created_timestamp")
    )
    parsed = _parse_iso_timestamp(ts)
    if parsed is None:
        return None
    return max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds())


def calibration_freshness_status(topology: PhysicalTopology, constraints: dict[str, object]) -> tuple[bool, str]:
    max_age = constraints.get("calibration_max_age_seconds")
    if max_age in {None, 0, ""}:
        return True, "calibration age check disabled"
    age = _calibration_age_seconds(topology)
    if age is None:
        return not bool(constraints.get("reject_stale_calibration", False)), "calibration timestamp unavailable"
    ok = age <= float(max_age)
    return ok, f"calibration_age_seconds={age:.0f}, max_age_seconds={float(max_age):.0f}"


def _edge_fidelity(topology: PhysicalTopology, left: str, right: str) -> float | None:
    calibration = topology.edge_calibrations.get(topology_edge_key((left, right)))
    if calibration is None or calibration.invalid:
        return None
    return calibration.cz_fidelity


def _effective_edge_fidelity(
    topology: PhysicalTopology,
    left: str,
    right: str,
    has_calibration: bool,
) -> float:
    fidelity = _edge_fidelity(topology, left, right)
    if fidelity is None:
        return 0.0 if has_calibration else 0.98
    return fidelity


def _safe_probability(value: float, floor: float = 1e-9) -> float:
    return min(1.0, max(floor, float(value)))


def _product(values: list[float]) -> float:
    result = 1.0
    for value in values:
        result *= _safe_probability(value)
    return result


def _metric_uncertainty(metrics: dict[str, float], *names: str) -> float:
    for name in names:
        for key in (f"{name}_uncertainty", name):
            value = metrics.get(key)
            if value is not None:
                return max(0.0, float(value))
    return 0.0


def _lower_confidence(value: float, uncertainty: float, sigma: float) -> float:
    return _safe_probability(value - max(0.0, sigma) * max(0.0, uncertainty))


def _node_readout_qnd(
    topology: PhysicalTopology,
    node: str,
    has_calibration: bool,
    require_qnd: bool = False,
) -> tuple[float, float]:
    calibration = topology.qubit_calibrations.get(node)
    if calibration is None:
        fallback = 0.0 if has_calibration else 0.98
        return fallback, fallback if require_qnd else 1.0

    readout = calibration.readout_fidelity
    qnd = calibration.qndness

    return (
        readout if readout is not None else (0.0 if has_calibration else 0.98),
        qnd if qnd is not None else (0.0 if require_qnd and has_calibration else 1.0),
    )


def _node_readout_bias(topology: PhysicalTopology, node: str) -> float:
    calibration = topology.qubit_calibrations.get(node)
    if calibration is None:
        return 0.0
    if calibration.error_0_to_1 is None or calibration.error_1_to_0 is None:
        return 0.0
    return abs(float(calibration.error_0_to_1) - float(calibration.error_1_to_0))


def _one_qubit_fidelity(topology: PhysicalTopology, node: str) -> float:
    calibration = topology.qubit_calibrations.get(node)
    if calibration is None or calibration.one_qubit_fidelity is None:
        return 0.999
    return float(calibration.one_qubit_fidelity)


def _coherence_survival(topology: PhysicalTopology, mapping: dict[int, str], depth: int, constraints: dict[str, object]) -> float:
    cz_dt = float(constraints.get("cz_layer_duration_seconds", 0.0) or 0.0)
    oneq_dt = float(constraints.get("oneq_layer_duration_seconds", 0.0) or 0.0)
    meas_dt = float(constraints.get("measurement_duration_seconds", 0.0) or 0.0)
    duration = depth * cz_dt + 2.0 * oneq_dt + meas_dt
    if duration <= 0:
        return 1.0
    factors: list[float] = []
    for physical_node in mapping.values():
        calibration = topology.qubit_calibrations.get(physical_node)
        t_ref = None if calibration is None else (calibration.t2_echo_time or calibration.t2_time or calibration.t1_time)
        if t_ref is not None and t_ref > 0:
            factors.append(math.exp(-duration / float(t_ref)))
    return _product(factors) if factors else 1.0

def _node_quality(topology: PhysicalTopology, node: str) -> float:
    calibration = topology.qubit_calibrations.get(node)
    if calibration is None:
        return 0.0

    values = [
        value
        for value in (calibration.readout_fidelity, calibration.qndness)
        if value is not None
    ]
    return min(values) if values else 0.0


def _incident_edge_score(
    topology: PhysicalTopology,
    node: str,
    physical_adjacency: dict[str, set[str]],
    has_calibration: bool,
) -> float:
    fidelities = [
        _effective_edge_fidelity(topology, node, neighbor, has_calibration)
        for neighbor in physical_adjacency.get(node, set())
    ]
    return sum(fidelities) / len(fidelities) if fidelities else 0.0


def _candidate_physical_nodes(topology: PhysicalTopology) -> list[str]:
    physical_adjacency = build_adjacency(topology.edges)
    has_calibration = _has_calibration(topology)

    return sorted(
        topology.nodes,
        key=lambda node: (
            _node_quality(topology, node),
            _incident_edge_score(topology, node, physical_adjacency, has_calibration),
            len(physical_adjacency.get(node, set())),
            -qubit_sort_key(node)[0],
        ),
        reverse=True,
    )


def _logical_order(graph: LogicalGraph) -> list[int]:
    logical_adjacency = _logical_adjacency(graph)

    return sorted(
        graph.nodes,
        key=lambda node: (
            len(logical_adjacency[node]),
            sum(len(logical_adjacency[n]) for n in logical_adjacency[node]),
            -node,
        ),
        reverse=True,
    )


def _extension_domain(
    logical_node: int,
    mapping: dict[int, str],
    used: frozenset[str],
    logical_adjacency: dict[int, set[int]],
    physical_adjacency: dict[str, set[str]],
    ordered_physical_nodes: list[str],
) -> list[str]:
    mapped_neighbors = [
        neighbor for neighbor in logical_adjacency[logical_node]
        if neighbor in mapping
    ]

    if not mapped_neighbors:
        candidates = ordered_physical_nodes
    else:
        possible: set[str] | None = None
        for neighbor in mapped_neighbors:
            neighbor_domain = physical_adjacency.get(mapping[neighbor], set())
            possible = set(neighbor_domain) if possible is None else possible & neighbor_domain
        candidates = [node for node in ordered_physical_nodes if node in (possible or set())]

    return [node for node in candidates if node not in used]


def _forward_degree_feasible(
    logical_node: int,
    physical_node: str,
    mapping: dict[int, str],
    used: frozenset[str],
    logical_adjacency: dict[int, set[int]],
    physical_adjacency: dict[str, set[str]],
) -> bool:
    unmapped_neighbors = [
        neighbor for neighbor in logical_adjacency[logical_node]
        if neighbor not in mapping
    ]

    if not unmapped_neighbors:
        return True

    available_neighbors = physical_adjacency.get(physical_node, set()) - set(used) - {physical_node}
    return len(available_neighbors) >= len(unmapped_neighbors)


def _partial_extension_cost(
    topology: PhysicalTopology,
    logical_node: int,
    physical_node: str,
    mapping: dict[int, str],
    logical_adjacency: dict[int, set[int]],
    weights: dict[str, float],
    constraints: dict[str, object],
    has_calibration: bool,
) -> tuple[bool, float, float, float]:
    min_cz = float(constraints["min_cz_fidelity"])
    min_readout = float(constraints["min_readout_fidelity"])
    hard_filter = bool(constraints["hard_filter_during_search"]) and not bool(
        constraints["include_rejected"]
    )

    readout, qnd = _node_readout_qnd(topology, physical_node, has_calibration, bool(constraints.get("require_qnd", False)))

    if hard_filter and readout < min_readout:
        return False, 0.0, 0.0, 0.0

    edge_cost = 0.0
    bad_edge_penalty = 0.0

    for logical_neighbor in logical_adjacency[logical_node]:
        if logical_neighbor not in mapping:
            continue

        physical_neighbor = mapping[logical_neighbor]
        fidelity = _effective_edge_fidelity(
            topology,
            physical_node,
            physical_neighbor,
            has_calibration,
        )

        if hard_filter and fidelity < min_cz:
            return False, 0.0, 0.0, 0.0

        if fidelity < min_cz:
            bad_edge_penalty += weights["bad_edge"]

        edge_cost += -math.log(max(fidelity, 1e-9))

    return True, edge_cost + bad_edge_penalty, 1.0 - readout, 1.0 - qnd


def _find_embeddings(
    topology: PhysicalTopology,
    graph: LogicalGraph,
    limit: int,
    weights: dict[str, float],
    constraints: dict[str, object],
) -> list[dict[int, str]]:
    if graph.is_star_like and not bool(constraints["allow_star"]):
        return []

    physical_adjacency = build_adjacency(topology.edges)
    logical_adjacency = _logical_adjacency(graph)
    logical_order = _logical_order(graph)
    physical_nodes = _candidate_physical_nodes(topology)
    has_calibration = _has_calibration(topology)

    beam_width = int(constraints["search_beam_width"])
    max_extensions = int(constraints["max_extensions_per_graph"])

    states = [_PartialState(0.0, {}, frozenset(), 0.0, 0.0, 0.0)]
    extensions = 0

    for logical_node in logical_order:
        next_states: list[_PartialState] = []

        for state in states:
            domain = _extension_domain(
                logical_node,
                state.mapping,
                state.used,
                logical_adjacency,
                physical_adjacency,
                physical_nodes,
            )

            for physical_node in domain:
                extensions += 1
                if extensions > max_extensions:
                    break

                if not _forward_degree_feasible(
                    logical_node,
                    physical_node,
                    state.mapping,
                    state.used,
                    logical_adjacency,
                    physical_adjacency,
                ):
                    continue

                ok, delta_edge, delta_readout, delta_qnd = _partial_extension_cost(
                    topology,
                    logical_node,
                    physical_node,
                    state.mapping,
                    logical_adjacency,
                    weights,
                    constraints,
                    has_calibration,
                )

                if not ok:
                    continue

                mapping = dict(state.mapping)
                mapping[logical_node] = physical_node

                edge_cost = state.edge_cost + delta_edge
                readout_cost = state.readout_cost + delta_readout
                qnd_cost = state.qnd_cost + delta_qnd

                rank = (
                    weights["edge"] * edge_cost
                    + weights["readout"] * readout_cost
                    + weights["qnd"] * qnd_cost
                    - 0.01 * len(mapping)
                )

                next_states.append(
                    _PartialState(
                        rank=rank,
                        mapping=mapping,
                        used=state.used | frozenset({physical_node}),
                        edge_cost=edge_cost,
                        readout_cost=readout_cost,
                        qnd_cost=qnd_cost,
                    )
                )

            if extensions > max_extensions:
                break

        if not next_states:
            return []

        states = sorted(
            next_states,
            key=lambda state: (
                state.rank,
                [qubit_sort_key(state.mapping[node]) for node in sorted(state.mapping)],
            ),
        )[:beam_width]

        if extensions > max_extensions:
            break

    complete = [state for state in states if len(state.mapping) == len(graph.nodes)]

    complete = sorted(
        complete,
        key=lambda state: (
            state.rank,
            [qubit_sort_key(state.mapping[node]) for node in sorted(state.mapping)],
        ),
    )

    return [dict(state.mapping) for state in complete[:limit]]


def _estimate_logical_cz_layers(graph: LogicalGraph) -> int:
    edge_degrees = {
        edge: sum(1 for other in graph.edges if edge[0] in other or edge[1] in other)
        for edge in graph.edges
    }

    edges = sorted(graph.edges, key=lambda edge: (-edge_degrees[edge], edge))

    layers: list[set[int]] = []

    for left, right in edges:
        for layer in layers:
            if left not in layer and right not in layer:
                layer.update({left, right})
                break
        else:
            layers.append({left, right})

    return len(layers)


def score_candidate(
    topology: PhysicalTopology,
    graph: LogicalGraph,
    mapping: dict[int, str],
    weights: dict[str, float],
    constraints: dict[str, object],
    layout_type: str = "custom",
) -> LayoutCandidate:
    min_cz = float(constraints.get("min_cz_fidelity", DEFAULT_CONSTRAINTS["min_cz_fidelity"]))
    min_readout = float(constraints.get("min_readout_fidelity", DEFAULT_CONSTRAINTS["min_readout_fidelity"]))
    allow_star = bool(constraints.get("allow_star", DEFAULT_CONSTRAINTS["allow_star"]))
    require_qnd = bool(constraints.get("require_qnd", False))
    uncertainty_sigma = float(constraints.get("uncertainty_sigma", 0.0) or 0.0)

    rejected = False
    reasons: list[str] = []
    physical_edges: list[tuple[str, str]] = []

    edge_cost = 0.0
    readout_cost = 0.0
    qnd_cost = 0.0
    readout_bias_cost = 0.0
    bad_edge_penalty = 0.0

    edge_fidelities: list[float] = []
    conservative_edge_fidelities: list[float] = []
    readout_fidelities: list[float] = []
    conservative_readout_fidelities: list[float] = []
    qnd_values: list[float] = []
    oneq_fidelities: list[float] = []

    weakest_edge: tuple[str, str] | None = None
    weakest_edge_fidelity = float("inf")
    weakest_qubit: str | None = None
    weakest_readout = float("inf")

    has_calibration = _has_calibration(topology)

    if graph.is_star_like and not allow_star:
        rejected = True
        reasons.append("star-like graph is not allowed for the main graph result")

    for left, right in graph.edges:
        physical_left = mapping[left]
        physical_right = mapping[right]
        physical_edges.append((physical_left, physical_right))

        calibration = topology.edge_calibrations.get(topology_edge_key((physical_left, physical_right)))
        fidelity = None if calibration is None or calibration.invalid else calibration.cz_fidelity
        uncertainty = 0.0 if calibration is None else _metric_uncertainty(calibration.metrics, "cz_fidelity", "irb_fidelity", "rb_fidelity")

        if fidelity is None:
            if has_calibration:
                rejected = True
                reasons.append(f"missing CZ fidelity for {physical_left}__{physical_right}")
            fidelity = 0.0 if has_calibration else 0.98

        conservative_fidelity = _lower_confidence(float(fidelity), uncertainty, uncertainty_sigma)

        if fidelity < min_cz:
            rejected = True
            reasons.append(f"CZ fidelity below threshold for {physical_left}__{physical_right}: {fidelity:.4f}")
            bad_edge_penalty += weights["bad_edge"]

        if fidelity < weakest_edge_fidelity:
            weakest_edge_fidelity = float(fidelity)
            weakest_edge = (physical_left, physical_right)

        edge_fidelities.append(float(fidelity))
        conservative_edge_fidelities.append(float(conservative_fidelity))
        edge_cost += -math.log(max(conservative_fidelity, 1e-9))

    stabilizer_weight_by_node = dict(zip(graph.nodes, stabilizer_weights(graph), strict=False))
    for logical_node, physical_node in mapping.items():
        calibration = topology.qubit_calibrations.get(physical_node)
        if calibration is None:
            if has_calibration:
                rejected = True
                reasons.append(f"missing qubit calibration for {physical_node}")
            readout = 0.0 if has_calibration else 0.98
            qnd = 0.0 if require_qnd and has_calibration else 1.0
            readout_uncertainty = 0.0
            qnd_missing = True
        else:
            readout = calibration.readout_fidelity
            qnd = calibration.qndness
            readout_uncertainty = _metric_uncertainty(calibration.metrics, "readout_fidelity")
            qnd_missing = qnd is None

            if readout is None:
                if has_calibration:
                    rejected = True
                    reasons.append(f"missing readout fidelity for {physical_node}")
                readout = 0.0 if has_calibration else 0.98

            if qnd is None:
                if require_qnd and has_calibration:
                    rejected = True
                    reasons.append(f"missing QNDness for {physical_node}")
                qnd = 0.0 if require_qnd and has_calibration else 1.0

        conservative_readout = _lower_confidence(float(readout), readout_uncertainty, uncertainty_sigma)

        if readout < min_readout:
            rejected = True
            reasons.append(f"readout fidelity below threshold for {physical_node}: {readout:.4f}")

        if readout < weakest_readout:
            weakest_readout = float(readout)
            weakest_qubit = physical_node

        local_weight = float(stabilizer_weight_by_node.get(logical_node, 1))
        readout_fidelities.append(float(readout))
        conservative_readout_fidelities.append(float(conservative_readout))
        qnd_values.append(float(qnd))
        oneq_fidelities.append(_one_qubit_fidelity(topology, physical_node))
        readout_cost += local_weight * (1.0 - conservative_readout)
        qnd_cost += 0.0 if qnd_missing and not require_qnd else 1.0 - float(qnd)
        readout_bias_cost += _node_readout_bias(topology, physical_node)

    weights_by_node = stabilizer_weights(graph)
    depth = _estimate_logical_cz_layers(graph)
    mean_weight = sum(weights_by_node) / len(weights_by_node)
    max_weight = max(weights_by_node)

    edge_product = _product(edge_fidelities)
    conservative_edge_product = _product(conservative_edge_fidelities)
    readout_product = _product(readout_fidelities)
    conservative_readout_product = _product(conservative_readout_fidelities)
    oneq_product = _product(oneq_fidelities)
    decoherence_survival = _coherence_survival(topology, mapping, depth, constraints)
    expected_witness_proxy = conservative_edge_product * conservative_readout_product * oneq_product * decoherence_survival
    expected_witness_cost = -math.log(max(expected_witness_proxy, 1e-12))

    cost = (
        -weights["n"] * graph.size
        + weights["edge"] * edge_cost
        + weights["readout"] * readout_cost
        + weights["qnd"] * qnd_cost
        + weights["depth"] * depth
        + weights["mean_weight"] * mean_weight
        + weights["max_weight"] * max_weight
        + weights.get("readout_bias", 0.0) * readout_bias_cost
        + weights.get("decoherence", 0.0) * (1.0 - decoherence_survival)
        + weights.get("expected_witness", 0.0) * expected_witness_cost
        + bad_edge_penalty
    )

    mean_edge = sum(edge_fidelities) / len(edge_fidelities) if edge_fidelities else float("nan")
    min_edge = min(edge_fidelities) if edge_fidelities else float("nan")
    mean_readout = sum(readout_fidelities) / len(readout_fidelities) if readout_fidelities else float("nan")
    min_readout_seen = min(readout_fidelities) if readout_fidelities else float("nan")

    return LayoutCandidate(
        graph=graph,
        mapping=dict(sorted(mapping.items())),
        physical_edges=physical_edges,
        cost=float("inf") if rejected else cost,
        score_components={
            "edge_cost": float(edge_cost),
            "readout_cost": float(readout_cost),
            "qnd_cost": float(qnd_cost),
            "readout_bias_cost": float(readout_bias_cost),
            "logical_cz_layers": float(depth),
            "estimated_cz_depth": float(depth),  # Backwards-compatible alias.
            "mean_stabilizer_weight": float(mean_weight),
            "max_stabilizer_weight": float(max_weight),
            "bad_edge_penalty": float(bad_edge_penalty),
            "min_cz_fidelity": float(min_edge),
            "mean_cz_fidelity": float(mean_edge),
            "product_cz_fidelity": float(edge_product),
            "conservative_product_cz_fidelity": float(conservative_edge_product),
            "min_readout_fidelity": float(min_readout_seen),
            "mean_readout_fidelity": float(mean_readout),
            "product_readout_fidelity": float(readout_product),
            "conservative_product_readout_fidelity": float(conservative_readout_product),
            "one_qubit_product_fidelity": float(oneq_product),
            "decoherence_survival_proxy": float(decoherence_survival),
            "expected_stabilizer_witness_proxy": float(expected_witness_proxy),
            "weakest_edge": "__".join(weakest_edge) if weakest_edge else "",
            "weakest_edge_fidelity": float(weakest_edge_fidelity) if weakest_edge is not None else float("nan"),
            "weakest_qubit": weakest_qubit or "",
            "weakest_readout_fidelity": float(weakest_readout) if weakest_qubit is not None else float("nan"),
        },
        layout_type=layout_type,
        rejected=rejected,
        rejection_reasons=reasons,
    )

def _sort_candidates(candidates: list[LayoutCandidate]) -> list[LayoutCandidate]:
    return sorted(
        candidates,
        key=lambda candidate: (
            candidate.rejected,
            candidate.cost,
            -candidate.graph.size,
            [qubit_sort_key(candidate.mapping[node]) for node in sorted(candidate.mapping)],
        ),
    )


def rank_layout_candidates(
    topology: PhysicalTopology,
    graphs: list[LogicalGraph],
    weights: dict[str, float] | None = None,
    constraints: dict[str, object] | None = None,
) -> list[LayoutCandidate]:
    resolved_weights = {**DEFAULT_WEIGHTS, **(weights or {})}
    resolved_constraints = {**DEFAULT_CONSTRAINTS, **(constraints or {})}

    max_candidates = int(resolved_constraints["max_candidates_per_graph"])
    include_rejected = bool(resolved_constraints["include_rejected"])
    embeddings_to_score = int(resolved_constraints["max_embeddings_to_score"])
    min_cz = float(resolved_constraints["min_cz_fidelity"])
    min_readout = float(resolved_constraints["min_readout_fidelity"])

    fresh_ok, fresh_msg = calibration_freshness_status(topology, resolved_constraints)
    if not fresh_ok and bool(resolved_constraints.get("reject_stale_calibration", False)):
        raise RuntimeError(f"Calibration freshness check failed: {fresh_msg}")
    if fresh_msg != "calibration age check disabled":
        print(f"[selector] calibration freshness: {fresh_msg}")

    print(
        "[selector] ranking "
        f"{len(graphs)} graphs  "
        f"min_cz={min_cz:.4f}  "
        f"min_readout={min_readout:.4f}  "
        f"max_candidates_per_graph={max_candidates}  "
        f"max_embeddings_to_score={embeddings_to_score}"
    )

    candidates: list[LayoutCandidate] = []

    for graph in graphs:
        embeddings = _find_embeddings(
            topology=topology,
            graph=graph,
            limit=embeddings_to_score,
            weights=resolved_weights,
            constraints=resolved_constraints,
        )

        graph_candidates = [
            score_candidate(topology, graph, mapping, resolved_weights, resolved_constraints)
            for mapping in embeddings
        ]

        graph_candidates = _sort_candidates(graph_candidates)

        accepted = [candidate for candidate in graph_candidates if not candidate.rejected]
        rejected = [candidate for candidate in graph_candidates if candidate.rejected]

        if include_rejected:
            selected = graph_candidates[:max_candidates]
        else:
            selected = accepted[:max_candidates]

        candidates.extend(selected)

        print(
            f"[selector]   {graph.name}: "
            f"{len(embeddings)} embeddings scored, "
            f"{len(accepted)} accepted, "
            f"{len(rejected)} rejected"
        )

        if accepted:
            best = accepted[0]
            sc = best.score_components
            print(
                f"[selector]     best cost={best.cost:.4f}  "
                f"min_cz={sc.get('min_cz_fidelity', float('nan')):.4f}  "
                f"mean_cz={sc.get('mean_cz_fidelity', float('nan')):.4f}  "
                f"min_readout={sc.get('min_readout_fidelity', float('nan')):.4f}  "
                f"logical_cz_layers={sc.get('logical_cz_layers', sc.get('estimated_cz_depth', 0)):.0f}"
            )
            print(f"[selector]     mapping={dict(sorted(best.mapping.items()))}")
        elif graph_candidates:
            sample_reasons: list[str] = []
            for candidate in graph_candidates[:5]:
                sample_reasons.extend(candidate.rejection_reasons)

            print(
                f"[selector]     WARNING: no accepted candidates. "
                f"Sample rejection reasons: {sample_reasons[:5]}"
            )
        else:
            print(f"[selector]     WARNING: no embeddings found")

    sorted_candidates = _sort_candidates(candidates)
    accepted_count = sum(1 for candidate in sorted_candidates if not candidate.rejected)

    if sorted_candidates and accepted_count > 0:
        best = sorted_candidates[0]
        sc = best.score_components

        print(
            f"[selector] best overall: {best.graph.name}  "
            f"cost={best.cost:.4f}  "
            f"min_cz={sc.get('min_cz_fidelity', float('nan')):.4f}  "
            f"mean_cz={sc.get('mean_cz_fidelity', float('nan')):.4f}  "
            f"min_readout={sc.get('min_readout_fidelity', float('nan')):.4f}  "
            f"logical_cz_layers={sc.get('logical_cz_layers', sc.get('estimated_cz_depth', 0)):.0f}"
        )
        print(f"[selector] mapping: {dict(sorted(best.mapping.items()))}")
    elif sorted_candidates:
        print(f"[selector] WARNING: all {len(sorted_candidates)} returned candidates are rejected")
    else:
        print("[selector] WARNING: no candidates returned")

    return sorted_candidates