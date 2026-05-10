from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any


from src.stats import wilson_interval

from src.project_types import (
    LogicalGraph,
    MeasurementSetting,
    PauliExpectationResult,
    ParityGameResult,
    ParityGameSettingResult,
    WitnessResult,
)


def normalize_counts(counts: Mapping[str, int] | None) -> dict[str, int]:
    normalized: dict[str, int] = {}
    if not counts:
        return normalized
    for bitstring, count in counts.items():
        cleaned = str(bitstring).replace(" ", "")
        normalized[cleaned] = normalized.get(cleaned, 0) + int(count)
    return normalized


def _bit_for_logical_qubit(bitstring: str, logical_qubit: int, bit_order: str) -> str:
    if bit_order == "qiskit":
        ordered = bitstring[::-1]
    elif bit_order == "left-to-right":
        ordered = bitstring
    else:
        raise ValueError(f"Unsupported bit_order: {bit_order}")
    if logical_qubit >= len(ordered):
        raise ValueError(f"Bitstring {bitstring!r} is too short for logical qubit {logical_qubit}.")
    return ordered[logical_qubit]


def _eigenvalue(bitstring: str, logical_qubit: int, bit_order: str) -> int:
    return 1 if _bit_for_logical_qubit(bitstring, logical_qubit, bit_order) == "0" else -1


def bitstring_to_eigenvalues(bitstring: str, n_qubits: int, bit_order: str = "qiskit") -> tuple[int, ...]:
    return tuple(_eigenvalue(bitstring, logical_qubit, bit_order) for logical_qubit in range(n_qubits))


def eigenvalue_to_bit(eigenvalue: int) -> int:
    if eigenvalue not in {-1, 1}:
        raise ValueError("Eigenvalue must be +1 or -1.")
    return 0 if eigenvalue == 1 else 1


def counts_to_pauli_expectation(
    counts: Mapping[str, int],
    pauli_string: str,
    confidence_level: float = 0.95,
    bit_order: str = "qiskit",
) -> PauliExpectationResult:
    normalized = normalize_counts(counts)
    total = sum(normalized.values())
    if total <= 0:
        return PauliExpectationResult(
            pauli_string=pauli_string,
            estimate=None,
            lower_bound=None,
            upper_bound=None,
            shots=0,
            metadata={"status": "not_evaluated", "reason": "no_measurement_shots"},
        )
    positive = 0
    for bitstring, count in normalized.items():
        product = 1
        for logical_qubit, basis in enumerate(pauli_string):
            if basis == "I":
                continue
            if basis not in {"X", "Y", "Z"}:
                raise ValueError(f"Unsupported Pauli basis {basis!r}.")
            product *= _eigenvalue(bitstring, logical_qubit, bit_order)
        if product == 1:
            positive += count
    lower_p, upper_p = wilson_interval(positive, total, confidence_level)
    estimate_p = positive / total if total else 0.0
    return PauliExpectationResult(
        pauli_string=pauli_string,
        estimate=2.0 * estimate_p - 1.0,
        lower_bound=2.0 * lower_p - 1.0,
        upper_bound=2.0 * upper_p - 1.0,
        shots=total,
    )


def win_rate_from_expectation(expectation: float, expected_sign: int) -> float:
    return 0.5 * (1.0 + expected_sign * expectation)


def ghz_parity_game_win(
    bitstring: str,
    input_bits: tuple[int, int, int],
    bit_order: str = "qiskit",
) -> bool:
    eigenvalues = bitstring_to_eigenvalues(bitstring, 3, bit_order=bit_order)
    outputs = tuple(eigenvalue_to_bit(value) for value in eigenvalues)
    return (outputs[0] ^ outputs[1] ^ outputs[2]) == (input_bits[0] | input_bits[1] | input_bits[2])


def classify_parity_game_claim(estimate: float, lower_bound: float, classical_threshold: float) -> tuple[str, str]:
    if lower_bound > classical_threshold:
        return (
            "certified_nonlocal_violation",
            "The live IQM data violates the classical bound for the 3-player GHZ parity game.",
        )
    if estimate > classical_threshold:
        return (
            "suggestive_not_certified",
            "The estimate exceeds the classical bound, but the current run is suggestive rather than validated.",
        )
    return (
        "no_nonlocal_claim",
        "The current run does not certify a non-local-game violation.",
    )


def classify_not_evaluated_claim() -> tuple[str, str]:
    return (
        "not_evaluated",
        "No QPU jobs were submitted or no measurement shots were recorded. No experimental claim is possible.",
    )


def _neighbors(graph: LogicalGraph) -> dict[int, list[int]]:
    neighbors = {node: [] for node in graph.nodes}
    for left, right in graph.edges:
        neighbors[left].append(right)
        neighbors[right].append(left)
    return {node: sorted(values) for node, values in neighbors.items()}


def _evaluate_projector_setting(
    graph: LogicalGraph,
    setting: MeasurementSetting,
    counts: Mapping[str, int],
    confidence_level: float,
    bit_order: str,
) -> dict[str, Any]:
    normalized = normalize_counts(counts)
    total = sum(normalized.values())
    successes = 0
    vertex_successes: dict[int, int] = {node: 0 for node in setting.measured_color_class}
    neighbors_map = _neighbors(graph)

    for bitstring, count in normalized.items():
        all_pass = True
        for node in setting.measured_color_class:
            val = _eigenvalue(bitstring, node, bit_order)
            for neighbor in neighbors_map[node]:
                try:
                    val *= _eigenvalue(bitstring, neighbor, bit_order)
                except ValueError:
                    pass
            if val == 1:
                vertex_successes[node] += count
            else:
                all_pass = False
        if all_pass:
            successes += count

    lower, upper = wilson_interval(successes, total, confidence_level)
    per_vertex: dict[str, Any] = {}
    for node in setting.measured_color_class:
        vlower, vupper = wilson_interval(vertex_successes[node], total, confidence_level)
        per_vertex[str(node)] = {
            "estimate": vertex_successes[node] / total if total else 0.0,
            "lower_bound": vlower,
            "upper_bound": vupper,
        }
    return {
        "estimate": successes / total if total else 0.0,
        "lower_bound": lower,
        "upper_bound": upper,
        "successes": successes,
        "shots": total,
        "per_vertex": per_vertex,
    }


def evaluate_graph_two_setting_witness(
    counts_by_setting: Mapping[str, Mapping[str, int]],
    graph: LogicalGraph,
    confidence_level: float = 0.95,
    bit_order: str = "qiskit",
) -> WitnessResult:
    if not graph.is_connected or not graph.is_two_colorable:
        return WitnessResult(
            name="graph_two_setting_stabilizer",
            estimate=0.0,
            lower_bound=0.0,
            upper_bound=0.0,
            threshold=1.5,
            passed=False,
            confidence_level=confidence_level,
            components={},
            notes=["Graph witness requires a connected 2-colorable graph."],
        )
    from src.measurements import build_two_setting_measurement_plan

    plan = build_two_setting_measurement_plan(graph)
    components: dict[str, Any] = {}
    for setting in plan.settings:
        setting_counts = counts_by_setting.get(setting.name)
        if setting_counts is None:
            setting_counts = counts_by_setting.get("A" if setting is plan.settings[0] else "B", {})
        components[setting.name] = _evaluate_projector_setting(
            graph,
            setting,
            setting_counts,
            confidence_level,
            bit_order,
        )
    first, second = (components[setting.name] for setting in plan.settings)
    estimate = float(first["estimate"] + second["estimate"])
    lower = float(first["lower_bound"] + second["lower_bound"])
    upper = float(first["upper_bound"] + second["upper_bound"])
    passed = lower > 1.5
    print(f"[witness] graph_two_setting_stabilizer  N={graph.size}  "
          f"P_A={first['estimate']:.4f} (LCB={first['lower_bound']:.4f})  "
          f"P_B={second['estimate']:.4f} (LCB={second['lower_bound']:.4f})")
    print(f"[witness]   sum={estimate:.4f}  LCB_sum={lower:.4f}  threshold=1.5  "
          f"→ {'PASS ✓' if passed else 'THRESHOLD NOT MET ✗'}")
    claim = None
    if passed:
        claim = (
            f"We validated genuine multipartite entanglement across {graph.size} connected qubits "
            "using a native non-star graph-state stabilizer witness."
        )
    return WitnessResult(
        name="graph_two_setting_stabilizer",
        estimate=estimate,
        lower_bound=lower,
        upper_bound=upper,
        threshold=1.5,
        passed=passed,
        confidence_level=confidence_level,
        components=components,
        claim=claim,
        notes=[] if passed else ["Certification requires LCB(<P_A>) + LCB(<P_B>) > 1.5."],
    )


def _correlator(
    counts: Mapping[str, int],
    confidence_level: float,
    bit_order: str,
    positive_for_same: bool = True,
) -> dict[str, float | int]:
    normalized = normalize_counts(counts)
    total = sum(normalized.values())
    positive = 0
    for bitstring, count in normalized.items():
        same = _bit_for_logical_qubit(bitstring, 0, bit_order) == _bit_for_logical_qubit(bitstring, 1, bit_order)
        if same == positive_for_same:
            positive += count
    lower_p, upper_p = wilson_interval(positive, total, confidence_level)
    estimate_p = positive / total if total else 0.0
    return {
        "estimate": 2.0 * estimate_p - 1.0,
        "lower_bound": 2.0 * lower_p - 1.0,
        "upper_bound": 2.0 * upper_p - 1.0,
        "positive": positive,
        "shots": total,
    }


