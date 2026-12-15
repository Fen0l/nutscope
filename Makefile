.PHONY: ci fmt lint test run dev dev-down demo demo-down site site-serve image chart

ci: lint test

fmt:
	uv run ruff format .
	uv run ruff check --fix .

lint:
	uv run ruff format --check .
	uv run ruff check .

test:
	uv run pytest -q

run:
	uv run nutscope --config nutscope.toml

dev:
	NUTSCOPE_UID=$$(id -u) docker compose -f dev/compose.yaml up --build --detach
	@echo "Grafana http://127.0.0.1:3000   Prometheus http://127.0.0.1:9090"

dev-down:
	docker compose -f dev/compose.yaml down

demo:
	docker compose -f demo/compose.yaml up --build --detach

demo-down:
	docker compose -f demo/compose.yaml down

image:
	docker build --tag nutscope:dev .

chart:
	helm lint charts/nutscope --set image.repository=nutscope \
		--set prismCentral.host=pc.example.com --set prismCentral.credentialSecret=nutscope

site:
	uv run python tools/site_catalog.py

site-serve: site
	uv run python -m http.server 8000 --bind 127.0.0.1 --directory _site
