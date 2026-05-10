.PHONY: install venv layouts benchmark fetch run jupyter clean

VENV = .venv
PIP  = $(VENV)/bin/pip
PY   = $(VENV)/bin/python

venv:
	python3.12 -m venv $(VENV)
	$(PIP) install --upgrade pip

install: venv
	$(PIP) install -r requirements.txt

layouts:
	$(PY) generate_all_layouts.py

benchmark:
	$(PY) ab_benchmark.py

fetch:
	$(PY) fetch_iqm_calibrations.py

run: layouts benchmark

jupyter:
	$(VENV)/bin/jupyter notebook notebook.ipynb

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	rm -rf .pytest_cache
