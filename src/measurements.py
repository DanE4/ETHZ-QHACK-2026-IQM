from __future__ import annotations

from src.project_types import LogicalGraph, MeasurementPlan, MeasurementSetting, NonlocalGamePlan, NonlocalGameSetting


def build_two_setting_measurement_plan(graph: LogicalGraph) -> MeasurementPlan:
    if not graph.is_two_colorable:
        raise ValueError("Two-setting graph-state witness requires a 2-colorable graph.")
    color_a, color_b = graph.color_classes
    setting_a = MeasurementSetting(
        name="color_a_x_color_b_z",
        bases={node: ("X" if node in color_a else "Z") for node in graph.nodes},
        measured_color_class=list(color_a),
    )
    setting_b = MeasurementSetting(
        name="color_a_z_color_b_x",
        bases={node: ("Z" if node in color_a else "X") for node in graph.nodes},
        measured_color_class=list(color_b),
    )
    return MeasurementPlan(name="graph_two_setting_stabilizer", settings=[setting_a, setting_b])



def build_ghz_parity_game_settings() -> NonlocalGamePlan:
    settings = [
        NonlocalGameSetting(name="XXX", input_bits=(0, 0, 0), bases={0: "X", 1: "X", 2: "X"}, expected_sign=1),
        NonlocalGameSetting(name="XYY", input_bits=(0, 1, 1), bases={0: "X", 1: "Y", 2: "Y"}, expected_sign=-1),
        NonlocalGameSetting(name="YXY", input_bits=(1, 0, 1), bases={0: "Y", 1: "X", 2: "Y"}, expected_sign=-1),
        NonlocalGameSetting(name="YYX", input_bits=(1, 1, 0), bases={0: "Y", 1: "Y", 2: "X"}, expected_sign=-1),
    ]
    return NonlocalGamePlan(
        name="ghz_parity_game_n3",
        n_qubits=3,
        settings=settings,
        classical_threshold=0.75,
        metadata={"state_family": "ghz"},
    )
