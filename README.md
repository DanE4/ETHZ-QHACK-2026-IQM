# ETHZ QHACK26 — Project

## Overview

Solution for the ETHZ Quantum Hackathon 2026. We implement a calibration-aware qubit layout selector for IQM hardware, validated with graph-state entanglement witnesses and a GHZ/Mermin parity game.

Main entry points:

- `notebook.ipynb` — interactive experiment (layout selection → QPU submission → witness analysis)
- `generate_all_layouts.py` — offline layout generation for all three backends
- `fetch_iqm_calibrations.py` — pull fresh calibration snapshots from IQM Resonance
- `ab_benchmark.py` — A/B comparison utilities

---

## Setup

### Requirements

Python **3.12** is required. The `iqm-client` package does not support Python 3.13+.

### Install

```bash
make install
```

This creates `.venv` using `python3.12` and installs all dependencies. Run once from a clean checkout.

To open the notebook afterwards:

```bash
make jupyter
```

---

## IQM Token

A valid IQM Resonance token is needed to connect to live backends (Emerald, Garnet, Sirius). It is **not** needed to run the offline layout generation or witness analysis on saved calibration data.

**Set up your token:**

```bash
cp .env.example .env
# then edit .env and paste your token:
# IQM_TOKEN=<your_token_here>
```

The token is loaded automatically from `.env` at notebook startup and by `fetch_iqm_calibrations.py`. You can also export it in your shell:

```bash
export IQM_TOKEN=<your_token_here>
```

> `.env` is gitignored — never commit your token.

### Fetch fresh calibration data

Once your token is set:

```bash
make fetch
```

This pulls live calibration snapshots from all three backends and saves them under `qpus/`. Pre-fetched snapshots are already included in the repo so offline runs work out of the box.

---

## Project Structure

```text
.
├── notebook.ipynb              # Main experiment notebook
├── generate_all_layouts.py     # Offline layout selection for all QPUs
├── fetch_iqm_calibrations.py   # Pull live calibration from IQM Resonance
├── ab_benchmark.py             # A/B layout comparison utilities
├── src/
│   ├── selector.py             # Calibration-aware beam-search layout selector
│   ├── graphs.py               # Graph family generation (chain, ladder, grid, …)
│   ├── witnesses.py            # Graph-state & GHZ/Mermin witness evaluation
│   ├── calibration.py          # IQM calibration JSON parsing
│   ├── live_calibration.py     # Live calibration fetching (backend.target / CDM)
│   ├── topology.py             # Physical topology construction
│   ├── circuits.py             # Qiskit circuit helpers
│   ├── measurements.py         # Two-setting measurement plan
│   ├── statistics.py           # Wilson confidence intervals
│   └── project_types.py        # Shared dataclasses
├── qpus/                       # Calibration snapshots (Emerald / Garnet / Sirius)
├── data/                       # Precomputed best_qubit_layout.json per backend
├── docs/                       # Architecture and method docs
└── tests/
```

---

## Make Targets

| Command | What it does |
| --- | --- |
| `make install` | Create `.venv` (Python 3.12) and install all deps |
| `make jupyter` | Open `notebook.ipynb` in the venv's Jupyter |
| `make fetch` | Pull fresh calibration from IQM Resonance (needs token) |
| `make layouts` | Run offline layout selection for all QPUs |
| `make benchmark` | Run A/B benchmark utilities |
| `make run` | `layouts` + `benchmark` in sequence |
| `make clean` | Remove `__pycache__` and test caches |

---

## Offline vs Live

| Task | Needs token? |
| --- | --- |
| Layout selection (`make layouts`) | No — uses saved calibration in `qpus/` |
| Witness analysis on saved results | No |
| Fetch fresh calibration (`make fetch`) | Yes |
| Notebook QPU submission cells | Yes |
| Notebook analysis cells | No |
