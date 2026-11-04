PYTHON ?= python3
VENV = .venv/bin/python

.PHONY: setup reproduce test serve
setup:
	$(PYTHON) -m venv .venv
	$(VENV) -m pip install -r requirements.lock
reproduce:
	$(VENV) run.py all --download
test:
	$(VENV) -m pytest -q
serve:
	$(VENV) -m http.server 8080 --directory dashboard/dist
