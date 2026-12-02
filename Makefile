.PHONY: infra up down migrate seed demo sim ingest router test lint
PYTHON ?= python3
infra up down migrate seed demo sim ingest router test lint:
	$(PYTHON) scripts/manage.py $@
