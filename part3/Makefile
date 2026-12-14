PYTHON ?= python3

.PHONY: experiment
experiment: .venv/.lab-deps
	.venv/bin/python -B run_experiments.py

.venv/.lab-deps: requirements.txt
	$(PYTHON) -m venv .venv
	.venv/bin/python -m pip install -r requirements.txt
	touch $@
