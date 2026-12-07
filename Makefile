.DEFAULT_GOAL := help
.PHONY: help check lint test eval run build clean

help: ## list the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

check: lint test ## lint and run the offline tests; never touches the screen or a paid API

lint: ## ruff lint and format check
	uv run ruff check .
	uv run ruff format --check .

test: ## the offline test suite
	uv run pytest -q

eval: ## score the decision model in CLICKER_DECIDER as NAME=<name> on dev, test and shuffled test, then report
	@test -n "$(NAME)" || { echo "usage: make eval NAME=<model name>"; exit 2; }
	uv run clicker-eval run $(NAME) --split dev
	uv run clicker-eval run $(NAME) --split test
	uv run clicker-eval run $(NAME) --split test --shuffled
	uv run clicker-eval report

run: ## run clicker with ARGS="goal ..." (takes over this machine's screen and input)
	uv run clicker $(ARGS)

build: ## build the wheel and sdist into dist/
	uv build

clean: ## remove build output and caches
	rm -rf dist .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -not -path './.venv/*' -exec rm -rf {} +
