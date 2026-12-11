PYTHON ?= $(shell if [ -x .venv/Scripts/python.exe ]; then echo .venv/Scripts/python.exe; elif [ -x .venv/bin/python ]; then echo .venv/bin/python; else echo python; fi)
STREAMLIT ?= $(shell if [ -x .venv/Scripts/streamlit.exe ]; then echo .venv/Scripts/streamlit.exe; elif [ -x .venv/bin/streamlit ]; then echo .venv/bin/streamlit; else echo streamlit; fi)

.PHONY: setup demo test verify explore rebuild sync-docs demo-beats

setup:
	python -m venv .venv
	$(PYTHON) -m pip install -r requirements.txt
	$(PYTHON) -m pip install -e . --no-deps

demo:
	$(STREAMLIT) run app/main.py -- --demo

test:
	$(PYTHON) -m pytest -v tests/

verify:
	$(PYTHON) scripts/verify.py

explore:
	@if [ -f scripts/explore.py ]; then $(PYTHON) scripts/explore.py; else $(PYTHON) -c "import relate; db=relate.connect('stores/madison.rl'); print(db.execute(open('cypher/binding_rule.cypher').read()).fetchall()); db.close()"; fi

rebuild:
	$(PYTHON) -m fleetkit.cli experiment --feeds madison --dates 2026-12-10,2026-12-12,2026-12-13 --config config.yaml --out results/exp1
	$(PYTHON) -m fleetkit.cli experiment --feeds kingston --dates 2026-12-10 --config config.yaml --out results/exp_val
	$(PYTHON) -c "import shutil; shutil.rmtree('runs/demo-madison-weekday', ignore_errors=True); shutil.copytree('results/madison-2026-12-10', 'runs/demo-madison-weekday')"
	$(PYTHON) scripts/sync_docs.py

sync-docs:
	$(PYTHON) scripts/sync_docs.py

demo-beats:
	$(PYTHON) scripts/demo_beats.py all
