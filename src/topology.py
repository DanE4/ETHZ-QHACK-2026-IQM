from __future__ import annotations

from collections import deque
from typing import Any

from src.calibration import edge_key, normalize_qubit_name, qubit_sort_key
from src.project_types import CalibrationSnapshot, PhysicalTopology


def normalize_edge(left: str, right: str) -> tuple[str, str]:
    key = edge_key(left, right)
    first, second = key.split("__")
    return (first, second)


def topology_edge_key(edge: tuple[str, str]) -> str:
    return edge_key(edge[0], edge[1])


def build_adjacency(edges: list[tuple[str, str]]) -> dict[str, set[str]]:
    adjacency: dict[str, set[str]] = {}
    for left, right in edges:
        adjacency.setdefault(left, set()).add(right)
        adjacency.setdefault(right, set()).add(left)
    return adjacency


def _backend_qubit_name(index: int, qubit_names: list[str] | None) -> str:
    if qubit_names and index < len(qubit_names):
        return normalize_qubit_name(qubit_names[index])
    return f"QB{index + 1}"


def _edges_from_backend_summary(backend_summary: dict[str, Any]) -> list[tuple[str, str]]:
    qubit_names = backend_summary.get("qubit_names")
    if qubit_names is not None:
        qubit_names = [normalize_qubit_name(str(name)) for name in qubit_names]
    edges: list[tuple[str, str]] = []
    for raw_edge in backend_summary.get("coupling_map", []):
        if len(raw_edge) != 2:
            continue
        left, right = raw_edge
        if isinstance(left, int) and isinstance(right, int):
            edges.append(normalize_edge(_backend_qubit_name(left, qubit_names), _backend_qubit_name(right, qubit_names)))
        else:
            edges.append(normalize_edge(str(left), str(right)))
    return sorted(set(edges), key=lambda edge: [qubit_sort_key(part) for part in edge])


def build_physical_topology(
    backend_summary: dict[str, Any] | None = None,
    calibration: CalibrationSnapshot | None = None,
) -> PhysicalTopology:
    backend_summary = dict(backend_summary or {})
    calibration_edges: list[tuple[str, str]] = []
    if calibration is not None:
        calibration_edges = [
            edge.physical_qubits
            for edge in calibration.edges.values()
            if edge.cz_fidelity is not None and not edge.invalid
        ]
    backend_edges = _edges_from_backend_summary(backend_summary)
    has_backend_topology = bool(backend_edges or backend_summary.get("qubit_names"))
    topology_source = "backend" if backend_edges else ("calibration" if calibration_edges else "empty")
    edges = sorted(set(backend_edges or calibration_edges), key=lambda edge: [qubit_sort_key(part) for part in edge])
    nodes = sorted(
        set(backend_summary.get("qubit_names", []))
        | {node for edge in edges for node in edge}
        | (set(calibration.qubits) if calibration is not None and not has_backend_topology else set()),
        key=qubit_sort_key,
    )
    return PhysicalTopology(
        name=str(backend_summary.get("name") or (calibration.dut_label if calibration else "offline-topology")),
        nodes=[normalize_qubit_name(str(node)) for node in nodes],
        edges=edges,
        qubit_calibrations=calibration.qubits if calibration is not None else {},
        edge_calibrations=calibration.edges if calibration is not None else {},
        metadata={
            "backend_summary": backend_summary,
            "topology_source": topology_source,
            "backend_edges_count": len(backend_edges),
            "calibration_edges_count": len(calibration_edges),
            "calibration_sha256": calibration.sha256 if calibration is not None else None,
            "calibration_created_timestamp": calibration.created_timestamp if calibration is not None else None,
            "calibration_end_timestamp": calibration.metadata.get("end_timestamp") if calibration is not None else None,
        },
    )


