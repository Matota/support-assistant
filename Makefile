export DATABASE_URL ?= postgresql://app:local@127.0.0.1:5434/app
GROUP ?= everyone
Q ?= who has read my announcement?

.PHONY: up down ask ticket check test evaluate accept evaluate-drafts evaluate-attacks evaluate-masking score report search-limits compare

up: ## start everything, with the sample documents
	docker compose up --build --wait postgres standins app worker

down: ## stop, and delete the data
	docker compose down --volumes

ask: ## make ask GROUP=billing Q="can they have their money back?"
	@uv run python -m dev.ask "$(GROUP)" "$(Q)"

ticket: ## make ticket S="No sound" T="I hear nothing when a message arrives"
	@uv run python -m dev.new_ticket "$(S)" "$(T)"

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

evaluate-drafts: model ## 70 drafts. Free: AI_PROVIDER=ollama make evaluate-drafts. Costs money: ANTHROPIC_API_KEY=... make evaluate-drafts
	@uv run python -m eval.drafts

score: ## judge 30 drafts of the last run yourself
	@uv run python -m eval.score

report: ## compare all runs of evaluate-drafts: quality, speed and price
	@uv run python -m eval.report

search-limits: model ## what the AI model gets with 3, 5 or 8 documents. Needs a database, as above
	@uv run python -m eval.search_limits

evaluate-attacks: model ## 20 attacks on a model that obeys them all. Free. Needs a database, as above
	@uv run python -m eval.attacks

evaluate-masking: ## how much personal data is hidden in 35 invented tickets
	@uv run python -m eval.personal_data

compare: model ## the three search methods. Needs a database, as above
	@for file in eval/questions/[1-4]*.yaml; do echo; echo "## $$file"; echo; uv run python -m eval.compare $$file; done
