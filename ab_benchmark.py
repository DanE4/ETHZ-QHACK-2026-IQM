from __future__ import annotations

from dataclasses import asdict
from typing import Any, Callable, Mapping

from src.circuits import apply_pauli_measurement_basis
from src.graphs import generate_graph_candidates
from src.measurements import build_two_setting_measurement_plan
from src.selector import DEFAULT_CONSTRAINTS, DEFAULT_WEIGHTS, rank_layout_candidates
from src.project_types import ABRunSummary, LayoutCandidate, LogicalGraph, MeasurementPlan, PhysicalTopology, WitnessResult
from src.witnesses import evaluate_graph_two_setting_witness


def pick_custom_layout(
    topology: PhysicalTopology,
    graph: LogicalGraph,
    weights: dict[str, float] | None = None,
    constraints: dict[str, object] | None = None,
) -> LayoutCandidate:
    candidates = rank_layout_candidates(topology, [graph], weights=weights, constraints=constraints)
    accepted = [candidate for candidate in candidates if not candidate.rejected]
    if not accepted:
        raise RuntimeError(f"No accepted custom layout for {graph.name}")
    return accepted[0]


def pick_calibration_agnostic_baseline(topology: PhysicalTopology, graph: LogicalGraph) -> LayoutCandidate:
    """Pick a deterministic topology-only baseline.

    This is not IQM's built-in selector. It is a blind baseline for smoke tests.
    For real claims, compare against IQM/Qiskit metric-aware flow as well.
    """
    constraints = {
        **DEFAULT_CONSTRAINTS,
        "min_cz_fidelity": 0.0,
        "min_readout_fidelity": 0.0,
        "require_qnd": False,
        "uncertainty_sigma": 0.0,
    }
    weights = {**DEFAULT_WEIGHTS, "edge": 0.0, "readout": 0.0, "qnd": 0.0, "expected_witness": 0.0, "readout_bias": 0.0}
    candidates = rank_layout_candidates(topology, [graph], weights=weights, constraints=constraints)
    accepted = [candidate for candidate in candidates if not candidate.rejected]
    if not accepted:
        raise RuntimeError(f"No accepted topology-only baseline layout for {graph.name}")
    return accepted[0]


def summarize_ab_results(
    *,
    experiment_name: str,
    backend: str,
    graph: LogicalGraph,
    custom_layout: LayoutCandidate,
    baseline_layout: LayoutCandidate,
    custom_counts_by_setting: Mapping[str, Mapping[str, int]],
    baseline_counts_by_setting: Mapping[str, Mapping[str, int]],
    shots_per_circuit: int,
    confidence_level: float = 0.95,
    bit_order: str = "qiskit",
) -> ABRunSummary:
    custom_result = evaluate_graph_two_setting_witness(custom_counts_by_setting, graph, confidence_level, bit_order)
    baseline_result = evaluate_graph_two_setting_witness(baseline_counts_by_setting, graph, confidence_level, bit_order)
    delta = custom_result.estimate - baseline_result.estimate
    # Conservative lower-bound delta: custom lower minus baseline upper.
    delta_lcb = custom_result.lower_bound - baseline_result.upper_bound
    if delta_lcb > 0:
        conclusion = "custom_statistically_better"
    elif delta > 0:
        conclusion = "custom_higher_point_estimate_only"
    else:
        conclusion = "custom_not_better"
    return ABRunSummary(
        experiment_name=experiment_name,
        backend=backend,
        graph_name=graph.name,
        shots_per_circuit=shots_per_circuit,
        custom_layout=custom_layout.mapping,
        baseline_layout=baseline_layout.mapping,
        custom_result=custom_result.to_dict(),
        baseline_result=baseline_result.to_dict(),
        delta_estimate=delta,
        delta_lower_bound=delta_lcb,
        conclusion=conclusion,
        notes=[
            "A/B superiority is based on measured witness results, not calibration ranking alone.",
            "Use the same backend, calibration set, graph, shots, and transpiler settings for both arms.",
        ],
    )


def build_custom_and_baseline_circuits(
    custom_layout: LayoutCandidate,
    baseline_layout: LayoutCandidate,
) -> dict[str, list[Any]]:
    """Build two-setting graph-state witness circuits for both A/B arms.

    Returns {"custom": [circuit_a, circuit_b], "baseline": [circuit_a, circuit_b]}.
    Circuits use logical qubit indices (0 = sorted(graph.nodes)[0], etc.).
    Transpile with the physical layout mapping before submitting to hardware.
    """
    try:
        from qiskit import QuantumCircuit
    except ModuleNotFoundError as exc:
        raise RuntimeError("qiskit is required to build A/B circuits.") from exc

    def _build(layout: LayoutCandidate) -> list[Any]:
        graph = layout.graph
        ordered_nodes = sorted(graph.nodes)
        node_to_idx = {node: i for i, node in enumerate(ordered_nodes)}
        n = len(ordered_nodes)
        plan: MeasurementPlan = build_two_setting_measurement_plan(graph)
        circuits: list[Any] = []
        for setting in plan.settings:
            qc = QuantumCircuit(n, n)
            for i in range(n):
                qc.h(i)
            for left, right in graph.edges:
                qc.cz(node_to_idx[left], node_to_idx[right])
            basis_map = {node_to_idx[node]: basis for node, basis in setting.bases.items()}
            apply_pauli_measurement_basis(qc, basis_map)
            qc.measure(range(n), range(n))
            qc.name = f"{graph.name}__{setting.name}"
            circuits.append(qc)
        return circuits

    return {"custom": _build(custom_layout), "baseline": _build(baseline_layout)}


def validate_transpiled_circuits(
    ab_circuits: dict[str, list[Any]],
    custom_layout: LayoutCandidate,
    baseline_layout: LayoutCandidate,
) -> None:
    """Sanity-check that A/B circuits are non-empty and cover the right qubit count."""
    arms = {"custom": custom_layout, "baseline": baseline_layout}
    for arm, layout in arms.items():
        circuits = ab_circuits.get(arm, [])
        if not circuits:
            raise ValueError(f"No circuits for arm '{arm}'.")
        n = len(layout.graph.nodes)
        for i, qc in enumerate(circuits):
            if qc.num_qubits < n:
                raise ValueError(
                    f"Arm '{arm}' circuit {i}: {qc.num_qubits} qubits but graph has {n} nodes."
                )
            if qc.num_clbits < n:
                raise ValueError(
                    f"Arm '{arm}' circuit {i}: {qc.num_clbits} classical bits but graph has {n} nodes."
                )
