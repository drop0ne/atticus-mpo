.PHONY: install run test lint typecheck all

install:
	pip install -e '.[dev]'

run:
	python main.py

test:
	pytest tests/ -v --cov --cov-report=term-missing

lint:
	ruff check .

typecheck:
	mypy .

all: lint typecheck test
