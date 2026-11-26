.PHONY: setup-backend setup-frontend run-backend run-frontend test eval docker-up docker-down

setup-backend:
	python3 -m venv .venv
	.venv/bin/pip install --upgrade pip
	.venv/bin/pip install -r backend/requirements.txt

setup-frontend:
	cd frontend && npm install

run-backend:
	cd backend && ../.venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

run-frontend:
	cd frontend && npm run dev

test:
	cd backend && ../.venv/bin/pytest -v

eval:
	.venv/bin/python evaluation/run_benchmark.py

docker-up:
	docker compose up --build

docker-down:
	docker compose down -v
