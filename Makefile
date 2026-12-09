.DEFAULT_GOAL := help
.PHONY: help check lint test eval eval-loop eval-browser train-data docs run build clean

help: ## list the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-13s %s\n", $$1, $$2}'

check: lint test ## lint and run the offline tests; never touches the screen or a paid API

lint: ## ruff lint, format check and ty type check
	uv run ruff check .
	uv run ruff format --check .
	uv run ty check

test: ## the offline test suite
	uv run pytest -q

eval: ## score the decision model in CLICKER_DECIDER as NAME=<name> on dev, test and shuffled test, then report
	@test -n "$(NAME)" || { echo "usage: make eval NAME=<model name>"; exit 2; }
	uv run clicker-eval run $(NAME) --split dev
	uv run clicker-eval run $(NAME) --split test
	uv run clicker-eval run $(NAME) --split test --shuffled
	uv run clicker-eval report

eval-loop: ## run the decision model in CLICKER_DECIDER through the simulated loop tasks as NAME=<name>; RECORD=1 keeps its replies for CI
	@test -n "$(NAME)" || { echo "usage: make eval-loop NAME=<model name> [RECORD=1]"; exit 2; }
	uv run clicker-eval loop $(NAME) $(if $(RECORD),--record)

eval-browser: ## run the browser loop on the fixture page inside the sandbox container as NAME=<name>
	@test -n "$(NAME)" || { echo "usage: make eval-browser NAME=<model name>"; exit 2; }
	scripts/sandbox run clicker-bench loop --fixture --out evals/results/$(NAME)/browser.json

train-data: ## build the training inputs (never dataset v0) into evals/datasets/train0
	uv run python -m typesafe_computer_use.evals.train evals/datasets/train0

docs: ## write the API reference, generated from the docstrings, to site/
	uv run --with pdoc pdoc -o site typesafe_computer_use typesafe_computer_use.browser typesafe_computer_use.testing

run: ## run clicker with ARGS="goal ..." (takes over this machine's screen and input)
	uv run clicker $(ARGS)

build: ## build the wheel and sdist into dist/
	uv build

clean: ## remove build output and caches
	rm -rf dist site .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -not -path './.venv/*' -exec rm -rf {} +
