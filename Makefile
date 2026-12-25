PYTHON ?= .venv/bin/python

.PHONY: install lint typecheck test eval-offline eval-live run docker-build

install:
	$(PYTHON) -m pip install -e ".[dev]"

lint:
	$(PYTHON) -m ruff check src tests

typecheck:
	$(PYTHON) -m mypy src

test:
	$(PYTHON) -m pytest -v

eval-offline:
	$(PYTHON) -m claims_triage.eval.runner --mode offline

eval-live:
	$(PYTHON) -m claims_triage.eval.runner --mode live

run:
	$(PYTHON) -m claims_triage.main

docker-build:
	docker build -t claims-triage:latest .
