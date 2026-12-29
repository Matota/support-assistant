export DATABASE_URL ?= postgresql://app:local@127.0.0.1:5434/app
GROUP ?= everyone
Q ?= who has read my announcement?

.PHONY: up down ask check test evaluate accept compare

up: ## start everything, with the sample documents
	docker compose up --build --wait postgres identity app

down: ## stop, and delete the data
	docker compose down --volumes

ask: ## make ask GROUP=billing Q="can they have their money back?"
	@uv run python -m dev.ask "$(GROUP)" "$(Q)"

check:
	uv run ruff format --check
	uv run ruff check
	uv run mypy

model:
	uv run assistant download-model model

test: model ## needs a database: docker compose up --wait postgres
	uv run pytest

evaluate: model ## the 60 questions; fails when quality drops. Needs a database, as above
	@uv run python -m eval.suite

accept: model ## make the present result the one to compare with
	@uv run python -m eval.suite --accept

compare: model ## the three search methods. Needs a database, as above
	@for file in eval/questions/[1-4]*.yaml; do echo; echo "## $$file"; echo; uv run python -m eval.compare $$file; done
