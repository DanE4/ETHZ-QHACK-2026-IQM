#!/usr/bin/env python3
"""Script to fetch and save live calibration data from IQM Resonance.

This script loads the IQM_TOKEN from your .env file, connects to the
supported Resonance backends (Emerald, Garnet, Sirius), fetches their
latest calibration snapshots, and saves them locally into the `qpus/`
directory for offline use.
"""

import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Ensure the package is importable
SCRIPT_DIR = Path(__file__).resolve().parent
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
    if _spec and _spec.loader:
        _pkg = importlib.util.module_from_spec(_spec)
        sys.modules[_pkg_name] = _pkg
        _spec.loader.exec_module(_pkg)
        __package__ = _pkg_name

from src.live_calibration import fetch_live_calibration


def main() -> None:
    load_dotenv()
    iqm_token = os.getenv("IQM_TOKEN")
    if not iqm_token:
        print("ERROR: IQM_TOKEN not found in environment or .env file.")
        print("Please copy .env.example to .env and fill in your token.")
        sys.exit(1)

    try:
        from iqm.qiskit_iqm import IQMProvider
    except ImportError:
        print("ERROR: iqm.qiskit_iqm package is not installed.")
        print("Please run `pip install qiskit-iqm iqm-client iqm-qubit-selector`.")
        sys.exit(1)

    supported_qpus = ["emerald", "garnet", "sirius"]

    print("Fetching calibrations from IQM Resonance...")

    for qpu in supported_qpus:
        print(f"\nProcessing QPU: {qpu.capitalize()}")
        url = f"https://cocos.resonance.iqm.fi/{qpu}"
        try:
            provider = IQMProvider(url, token=iqm_token)
            backend = provider.get_backend()
        except Exception as exc:
            print(f"Failed to connect to {qpu.capitalize()} at {url}: {exc}")
            continue

        print(f"Connected to {backend.name}. Fetching snapshot...")
        snapshot = fetch_live_calibration(backend, calibration_source="iqm")
        if snapshot is None:
            print(f"Failed to retrieve snapshot for {qpu.capitalize()}.")
            continue

        # Convert snapshot dataclass to dict and write out JSON
        payload = snapshot.to_dict()

        output_dir = SCRIPT_DIR / "qpus" / qpu.capitalize()
        output_dir.mkdir(parents=True, exist_ok=True)
        output_file = output_dir / f"{qpu}_calibration.json"

        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, sort_keys=False)
            f.write("\n")

        print(f"Saved {qpu.capitalize()} calibration to {output_file.relative_to(SCRIPT_DIR)}")

    print("\nCalibration fetch complete.")


if __name__ == "__main__":
    main()
