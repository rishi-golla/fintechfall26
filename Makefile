.PHONY: infra up down migrate seed demo sim ingest router test lint agents investigate
PYTHON ?= python3
infra up down migrate seed demo sim ingest router test lint agents investigate:
	$(PYTHON) scripts/manage.py $@
