#!/usr/bin/env python3
"""Generate best_qubit_layout.json for every configured QPU.

Usage, from solution_v1/:
    python generate_all_layouts.py

The script runs the offline selector pipeline for each configured QPU and writes:
    solution_v1/data/<backend>/best_qubit_layout.json

Notes:
    * This is an offline layout-selection helper. It does not prove that a layout
      is better than IQM's built-in selection. Use live A/B runs for that.
    * The selector's CZ-layer value is a logical edge-coloring estimate, not a
      hardware-scheduled duration.
    * Sirius/star-style devices are handled with an explicit "prefer largest"
      policy because the goal there is normally maximum entanglement size.
"""

from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Ensure the package is importable even when run as a standalone script.
# 'final-1' contains a hyphen, so we register it under the name 'final_1'.
# ---------------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent

if __name__ == "__main__" and __package__ is None:
    import importlib.util

    _pkg_name = "final_1"
    _init_py = SCRIPT_DIR / "__init__.py"
    _init_py.touch(exist_ok=True)

    _spec = importlib.util.spec_from_file_location(
        _pkg_name,
        _init_py,
        submodule_search_locations=[str(SCRIPT_DIR)],
    )
    _pkg = importlib.util.module_from_spec(_spec)
    sys.modules[_pkg_name] = _pkg
    _spec.loader.exec_module(_pkg)

    __package__ = _pkg_name

from src.calibration import load_calibration_snapshot
from src.graphs import generate_graph_candidates
from src.selector import DEFAULT_CONSTRAINTS, DEFAULT_WEIGHTS, rank_layout_candidates
from src.topology import build_physical_topology

# ---------------------------------------------------------------------------
# Shared selector configuration.
# Keep these close to selector.DEFAULT_* and override only experiment policy.
# ---------------------------------------------------------------------------
SELECTOR_WEIGHTS = {
    **DEFAULT_WEIGHTS,
    "n": 1.0,
    "edge": 8.0,
    "readout": 3.0,
    "qnd": 0.25,
    "depth": 0.20,
    "mean_weight": 0.3,
    "max_weight": 0.4,
    "expected_witness": 5.0,
    "readout_bias": 0.5,
    "decoherence": 2.0,
    "bad_edge": 1000.0,
}

# Star topology policy: prefer larger N, but still let fidelity/witness terms
# choose between layouts of the same size.
STAR_SELECTOR_WEIGHTS = {
    **SELECTOR_WEIGHTS,
    "n": 5.0,
    "edge": 4.0,
    "depth": 0.05,
    "mean_weight": 0.1,
    "max_weight": 0.1,
    "star": 0.0,
}

BASE_SELECTOR_CONSTRAINTS = {
    **DEFAULT_CONSTRAINTS,
    "min_cz_fidelity": 0.95,
    "min_readout_fidelity": 0.90,
    "allow_star": False,
    "require_qnd": False,
    "include_rejected": False,
    "uncertainty_sigma": 1.0,
    "shots": 1024,
    # No fake duration model. Set real durations in a QPU config if available.
    "cz_layer_duration_seconds": 0.0,
    "oneq_layer_duration_seconds": 0.0,
    "measurement_duration_seconds": 0.0,
    # Leave unset for static/offline snapshots. Use a value and set
    # reject_stale_calibration=True only in live/preflight jobs.
    "calibration_max_age_seconds": None,
    "reject_stale_calibration": False,
}

# ---------------------------------------------------------------------------
# QPU definitions.
# Each QPU can override graph families, sizes, constraints, and weights.
# ---------------------------------------------------------------------------
QPUS: list[dict[str, Any]] = [
    {
        "backend": "emerald",
        "calibration_path": SCRIPT_DIR / "qpus" / "Emerald" / "emerald_calibration.json",
        "graph_families": ["chain", "ladder", "grid", "bell_pairs"],
        "graph_sizes": [2, 4, 6, 10, 14, 20, 25],
        "constraints": {
            **BASE_SELECTOR_CONSTRAINTS,
            "min_cz_fidelity": 0.95,
            "min_readout_fidelity": 0.90,
        },
    },
    {
        "backend": "garnet",
        "calibration_path": SCRIPT_DIR / "qpus" / "Garnet" / "garnet_calibration.json",
        "graph_families": ["chain", "ladder", "grid", "bell_pairs"],
        "graph_sizes": [2, 4, 6, 10, 14, 20],
        "constraints": {
            **BASE_SELECTOR_CONSTRAINTS,
            "min_cz_fidelity": 0.95,
            "min_readout_fidelity": 0.90,
        },
    },
    {
        # Sirius is treated as a star-style QPU. Star graphs are allowed here.
        "backend": "sirius",
        "calibration_path": SCRIPT_DIR / "qpus" / "Sirius" / "sirius_calibration.json",
        "graph_families": ["star", "chain", "bell_pairs"],
        "graph_sizes": [2, 3, 4, 5, 6, 8, 10, 12, 14, 16],
        "constraints": {
            **BASE_SELECTOR_CONSTRAINTS,
            "min_cz_fidelity": 0.90,
            "min_readout_fidelity": 0.90,
            "allow_star": True,
        },
        "allow_star": True,
        "prefer_largest": True,
        "selector_weights": STAR_SELECTOR_WEIGHTS,
    },
]


def _json_safe(value: Any) -> Any:
    """Convert NaN/inf and nested structures to JSON-safe values."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def _resolve_calibration_path(path: Path) -> Path:
    return path


def _graph_generation_constraints(family: str, allow_star: bool) -> dict[str, object]:
    """Use family-appropriate graph filters.

    Bell-pair benchmarking is intentionally disconnected by default. Forcing
    require_connected=True would remove the Bell-pair graphs.
    """
    return {
        "require_connected": family not in {"bell", "bell_pairs"},
        "require_two_colorable": True,
        "allow_star": allow_star or family in {"star", "ghz"},
    }


def _select_best_candidate(candidates: list[Any], prefer_largest: bool) -> Any:
    if prefer_largest:
        return sorted(
            candidates,
            key=lambda candidate: (
                -candidate.graph.size,
                candidate.cost,
                -float(candidate.score_components.get("expected_stabilizer_witness_proxy", 0.0) or 0.0),
            ),
        )[0]
    return candidates[0]


def _layout_to_json(candidate: Any, topology: Any, backend_name: str, calibration_path: Path, selection_policy: str) -> dict[str, Any]:
    """Convert a LayoutCandidate to a stable JSON schema."""
    graph = candidate.graph
    ordered_logical_nodes = sorted(candidate.mapping)
    score_components = dict(candidate.score_components)

    payload = {
        "schema_version": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "backend": backend_name,
        "N": graph.size,
        "selection_policy": selection_policy,
        "cost": candidate.cost,
        "layout_type": candidate.layout_type,
        "rejected": candidate.rejected,
        "rejection_reasons": list(candidate.rejection_reasons),
        "calibration_sha256": topology.metadata.get("calibration_sha256", ""),
        "calibration_source_path": str(calibration_path),
        "calibration_created_timestamp": topology.metadata.get("calibration_created_timestamp"),
        "calibration_end_timestamp": topology.metadata.get("calibration_end_timestamp"),
        "topology_source": topology.metadata.get("topology_source"),
        "backend_edges_count": topology.metadata.get("backend_edges_count"),
        "calibration_edges_count": topology.metadata.get("calibration_edges_count"),
        "graph_family": graph.family,
        "logical_graph": {
            "color_classes": [list(cls) for cls in graph.color_classes],
            "edges": [list(edge) for edge in graph.edges],
            "family": graph.family,
            "is_connected": graph.is_connected,
            "is_star_like": graph.is_star_like,
            "is_two_colorable": graph.is_two_colorable,
            "name": graph.name,
            "nodes": list(graph.nodes),
        },
        "logical_to_physical": {str(k): candidate.mapping[k] for k in ordered_logical_nodes},
        "selected_physical_qubits": [candidate.mapping[k] for k in ordered_logical_nodes],
        "selected_physical_couplers": [list(edge) for edge in candidate.physical_edges],
        "score_components": score_components,
        "score_summary": {
            "min_cz_fidelity": score_components.get("min_cz_fidelity"),
            "mean_cz_fidelity": score_components.get("mean_cz_fidelity"),
            "min_readout_fidelity": score_components.get("min_readout_fidelity"),
            "mean_readout_fidelity": score_components.get("mean_readout_fidelity"),
            "expected_stabilizer_witness_proxy": score_components.get("expected_stabilizer_witness_proxy"),
            "expected_graph_fidelity_proxy": score_components.get("expected_graph_fidelity_proxy"),
            "logical_cz_layers": score_components.get("logical_cz_layers"),
            "witness_standard_error_proxy": score_components.get("witness_standard_error_proxy"),
            "witness_z_margin_proxy": score_components.get("witness_z_margin_proxy"),
        },
    }
    return _json_safe(payload)


def generate_layout_for_qpu(qpu: dict[str, Any]) -> None:
    backend = str(qpu["backend"])
    cal_path = _resolve_calibration_path(Path(qpu["calibration_path"]))
    graph_families = list(qpu.get("graph_families", ["chain", "ladder", "grid"]))
    graph_sizes = list(qpu.get("graph_sizes", [6, 10, 14, 20, 25]))
    constraints = {**BASE_SELECTOR_CONSTRAINTS, **qpu.get("constraints", {})}
    allow_star = bool(qpu.get("allow_star", constraints.get("allow_star", False)))
    prefer_largest = bool(qpu.get("prefer_largest", False))
    weights = {**SELECTOR_WEIGHTS, **qpu.get("selector_weights", {})}

    print(f"\n{'=' * 72}")
    print(f"  QPU: {backend.upper()}")
    print(f"  Calibration: {cal_path}")
    print(f"  Families: {graph_families}  Sizes: {graph_sizes}")
    print(
        "  Constraints: "
        f"min_cz={constraints['min_cz_fidelity']}  "
        f"min_readout={constraints['min_readout_fidelity']}  "
        f"allow_star={allow_star}  require_qnd={constraints.get('require_qnd', False)}"
    )
    if prefer_largest:
        print("  Mode: prefer largest N, then lowest cost")
    print(f"{'=' * 72}\n")

    if not cal_path.exists():
        print(f"  ERROR: calibration file not found, skipping {backend}")
        return

    calibration = load_calibration_snapshot(str(cal_path))
    topology = build_physical_topology({"name": backend}, calibration=calibration)
    print(
        f"[{backend}] topology: {len(topology.nodes)} qubits, "
        f"{len(topology.edges)} CZ edges, source={topology.metadata.get('topology_source')}"
    )

    graphs = []
    for family in graph_families:
        graphs.extend(
            generate_graph_candidates(
                family,
                graph_sizes,
                constraints=_graph_generation_constraints(family, allow_star),
            )
        )
    print(f"[{backend}] generated {len(graphs)} logical graph candidates")

    if not graphs:
        print(f"  WARNING: no logical graphs generated for {backend}")
        return

    selector_constraints = {
        **constraints,
        "allow_star": allow_star,
        "include_rejected": False,
    }
    candidates = rank_layout_candidates(
        topology,
        graphs,
        weights=weights,
        constraints=selector_constraints,
    )
    accepted = [candidate for candidate in candidates if not candidate.rejected]
    print(f"[{backend}] {len(accepted)} accepted, {len(candidates) - len(accepted)} rejected")

    if not accepted:
        print(f"  WARNING: no accepted layouts for {backend}")
        return

    selection_policy = "prefer_largest_then_cost" if prefer_largest else "selector_cost"
    best = _select_best_candidate(accepted, prefer_largest)

    sc = best.score_components
    print(
        f"[{backend}] BEST: {best.graph.name}  N={best.graph.size}  "
        f"cost={best.cost:.4f}  "
        f"witness={sc.get('expected_stabilizer_witness_proxy', float('nan')):.4f}  "
        f"min_cz={sc.get('min_cz_fidelity', float('nan')):.4f}  "
        f"min_readout={sc.get('min_readout_fidelity', float('nan')):.4f}  "
        f"qubits={[best.mapping[k] for k in sorted(best.mapping)]}"
    )

    output_dir = SCRIPT_DIR / "data" / backend
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "best_qubit_layout.json"

    payload = _layout_to_json(best, topology, backend, cal_path, selection_policy)
    output_path.write_text(
        json.dumps(payload, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    print(f"[{backend}] written to {output_path}")


def main() -> None:
    print("Generating best qubit layouts for all configured QPUs...\n")
    for qpu in QPUS:
        generate_layout_for_qpu(qpu)

    print(f"\n{'=' * 72}")
    print("  SUMMARY")
    print(f"{'=' * 72}")
    for qpu in QPUS:
        backend = str(qpu["backend"])
        output = SCRIPT_DIR / "data" / backend / "best_qubit_layout.json"
        if output.exists():
            data = json.loads(output.read_text(encoding="utf-8"))
            score = data.get("score_summary", {})
            print(
                f"  OK {backend:10s}  N={data['N']:3d}  "
                f"graph={data['graph_family']:12s}  cost={data['cost']:.4f}  "
                f"witness={score.get('expected_stabilizer_witness_proxy')}  "
                f"qubits={data['selected_physical_qubits']}"
            )
        else:
            print(f"  MISS {backend:10s}  no layout generated")
    print(f"{'=' * 72}")


if __name__ == "__main__":
    main()
