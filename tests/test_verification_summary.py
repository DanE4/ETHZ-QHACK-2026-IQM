from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.graphs import make_logical_graph
from src.project_types import LayoutCandidate, ParityGameResult, WitnessResult
from src.verification_summary import (
    build_final_entanglement_verification_summary,
    render_final_verification_markdown,
)


def _graph(n: int = 12):
    return make_logical_graph(
        name=f"chain_{n}",
        family="chain",
        nodes=list(range(n)),
        edges=[(index, index + 1) for index in range(n - 1)],
    )


def _witness(
    *,
    name: str = "graph_two_setting_stabilizer",
    estimate: float = 1.7,
    lower_bound: float = 1.6,
    upper_bound: float = 1.8,
    threshold: float = 1.5,
    passed: bool = True,
    claim: str | None = None,
) -> WitnessResult:
    return WitnessResult(
        name=name,
        estimate=estimate,
        lower_bound=lower_bound,
        upper_bound=upper_bound,
        threshold=threshold,
        passed=passed,
        confidence_level=0.95,
        components={},
        claim=claim,
    )


def _parity(*, passed: bool = True) -> ParityGameResult:
    return ParityGameResult(
        backend="test_backend",
        mode="simulate",
        live_job_ids=[],
        timestamp="2026-05-10T00:00:00",
        shots=1000,
        confidence=0.95,
        n_qubits=3,
        physical_qubits=["QB1", "QB2", "QB3"],
        game_name="ghz_parity_game_n3",
        settings=[],
        per_setting_counts={},
        per_setting_win_rate={},
        aggregate_win_rate=0.82 if passed else 0.70,
        lower_confidence_bound=0.78 if passed else 0.66,
        upper_confidence_bound=0.86 if passed else 0.74,
        classical_threshold=0.75,
        claim_status="certified_nonlocal_violation" if passed else "no_nonlocal_claim",
        claim_text="The live IQM data violates the classical bound for the 3-player GHZ parity game."
        if passed
        else "The current run does not certify a non-local-game violation.",
    )


def test_graph_witness_passes_even_when_parity_fails():
    summary = build_final_entanglement_verification_summary(
        experiment_name="graph_test",
        graph_result=_witness(passed=True),
        parity_result=_parity(passed=False),
        graph=_graph(),
    )

    assert summary.final_status == "THRESHOLD PASSED"
    assert summary.primary_certificate is not None
    assert summary.primary_certificate.claim_type == "biseparable_or_GME_graph_state_certificate"
    assert all(item.role == "diagnostic" for item in summary.diagnostics if item.claim_type == "three_qubit_nonlocal_game")


def test_graph_witness_failure_is_not_rescued_by_passing_parity_game():
    graph_result = _witness(estimate=1.55, lower_bound=1.45, upper_bound=1.65, passed=False)
    summary = build_final_entanglement_verification_summary(
        experiment_name="graph_test",
        graph_result=graph_result,
        parity_result=_parity(passed=True),
        graph=_graph(),
    )
    rendered = render_final_verification_markdown(summary)

    assert summary.final_status == "SUGGESTIVE ONLY"
    assert summary.final_claim is None
    assert any(item.claim_type == "three_qubit_nonlocal_game" and item.role == "diagnostic" for item in summary.diagnostics)
    assert "12-qubit entanglement validated" not in rendered
    assert "3-qubit parity-game diagnostic passed" in rendered
    assert "Final graph-state status: THRESHOLD NOT MET" in rendered


def test_missing_graph_witness_with_passing_parity_game_does_not_certify_graph_state():
    summary = build_final_entanglement_verification_summary(
        experiment_name="graph_test",
        parity_result=_parity(passed=True),
        graph=_graph(),
    )

    assert summary.final_status == "THRESHOLD NOT MET"
    assert summary.final_claim is None
    assert any("no graph-state witness result" in warning for warning in summary.warnings)


def test_bell_witness_is_two_qubit_diagnostic_for_large_graph():
    bell = _witness(
        name="bell_phi_plus_fidelity",
        estimate=0.72,
        lower_bound=0.61,
        upper_bound=0.80,
        threshold=0.5,
        passed=True,
        claim="We validated Bell-pair entanglement involving 2 physical qubits.",
    )

    summary = build_final_entanglement_verification_summary(
        experiment_name="graph_test",
        graph_result=_witness(estimate=1.3, lower_bound=1.2, upper_bound=1.4, passed=False),
        bell_results=[bell],
        graph=_graph(),
    )

    assert summary.primary_certificate is not None
    assert summary.primary_certificate.claim_type == "biseparable_or_GME_graph_state_certificate"
    assert any(item.claim_type == "bell_pair_fidelity_witness" and item.role == "diagnostic" for item in summary.diagnostics)


def test_sampled_mermin_pass_is_proxy_only_without_subset_bound():
    summary = build_final_entanglement_verification_summary(
        experiment_name="sampled_ghz",
        sampled_setting_claim={
            "n": 12,
            "measured_settings": 64,
            "full_settings": 2048,
            "proxy_estimate": 0.65,
            "proxy_lower_bound": 0.56,
            "threshold": 0.5,
        },
        metadata={"experiment_type": "sampled_ghz_mermin"},
    )

    assert summary.final_status == "THRESHOLD NOT MET"
    assert summary.proxies[0].status == "sampled_proxy_only"
    assert any("Sampled GHZ/Mermin settings are proxy evidence" in warning for warning in summary.warnings)


def test_ab_point_estimate_only_is_suggestive_not_statistically_better():
    summary = build_final_entanglement_verification_summary(
        experiment_name="ab_test",
        ab_summary={
            "graph_name": "chain_8",
            "custom_result": {"estimate": 1.60, "lower_bound": 1.45},
            "baseline_result": {"estimate": 1.50, "upper_bound": 1.55},
            "delta_estimate": 0.10,
            "delta_lower_bound": -0.10,
            "conclusion": "custom_higher_point_estimate_only",
        },
        metadata={"experiment_type": "ab_comparison"},
    )

    ab_items = [item for item in summary.diagnostics if item.role == "ab_comparison"]
    assert ab_items[0].status == "suggestive"
    assert not ab_items[0].passed


def test_ab_custom_lower_bound_above_baseline_upper_bound_is_statistically_better():
    summary = build_final_entanglement_verification_summary(
        experiment_name="ab_test",
        ab_summary={
            "graph_name": "chain_8",
            "custom_result": {"estimate": 1.70, "lower_bound": 1.61},
            "baseline_result": {"estimate": 1.45, "upper_bound": 1.55},
            "delta_estimate": 0.25,
            "delta_lower_bound": 0.06,
            "conclusion": "custom_statistically_better",
        },
        metadata={"experiment_type": "ab_comparison"},
    )

    ab_items = [item for item in summary.diagnostics if item.role == "ab_comparison"]
    assert ab_items[0].status == "statistically_better"
    assert ab_items[0].passed


def test_selector_expected_witness_proxy_renders_as_proxy_not_proof():
    graph = _graph(4)
    candidate = LayoutCandidate(
        graph=graph,
        mapping={0: "QB1", 1: "QB2", 2: "QB3", 3: "QB4"},
        physical_edges=[("QB1", "QB2"), ("QB2", "QB3"), ("QB3", "QB4")],
        cost=1.0,
        score_components={"expected_stabilizer_witness_proxy": 0.72},
    )

    summary = build_final_entanglement_verification_summary(
        experiment_name="selector_test",
        selector_candidate=candidate,
        metadata={"experiment_type": "selector_only"},
    )
    rendered = render_final_verification_markdown(summary)

    assert "Proxy/layout/calibration evidence" in rendered
    assert "Expected witness proxy" in rendered
    assert "Selected physical qubits" in rendered
    assert any("not experimental entanglement certificates" in warning for warning in summary.warnings)


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            suite.addTest(unittest.FunctionTestCase(fn))
    return suite


if __name__ == "__main__":
    unittest.main()
