from __future__ import annotations

from typing import Any

from src.project_types import GHZCircuitMetadata, LayoutCandidate, LogicalGraph, MeasurementPlan


def _require_qiskit() -> Any:
    try:
        from qiskit import QuantumCircuit
    except ModuleNotFoundError as exc:
        raise RuntimeError("qiskit is required to build circuits. Install the project dependencies first.") from exc
    return QuantumCircuit



def apply_pauli_measurement_basis(circuit: Any, basis_map: dict[int, str]) -> Any:
    for node, basis in basis_map.items():
        if basis == "X":
            circuit.h(node)
        elif basis == "Y":
            circuit.sdg(node)
            circuit.h(node)
        elif basis == "Z":
            continue
        else:
            raise ValueError(f"Unsupported measurement basis {basis!r}.")
    return circuit

