.PHONY: install test eval eval-live lint format run adk-web clean

install:
	uv sync --extra dev

install-gcp:
	uv sync --extra dev --extra gcp

test:
	uv run pytest

eval:
	uv run python -m evals.run_eval

eval-live:
	uv run --extra eval adk eval canopy_watershed_planner evals/canopy_planner.evalset.json --config_file_path=evals/test_config.json

lint:
	uv run ruff check canopy_watershed_planner tests evals

format:
	uv run ruff format canopy_watershed_planner tests evals

run:
	uv run canopy-planner

adk-web:
	uv run adk web .

clean:
	rm -rf .data .pytest_cache .ruff_cache dist build *.egg-info
