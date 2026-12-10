# The ADK course creator (researcher, judge, content builder, orchestrator over A2A)
# with Sentry Agent Tracing. Runs on the active python3; Gemini through Vertex AI.

TOPIC ?= Curling

.PHONY: all help install lint run down ask logs deploy url clean

all: help

help:
	@echo "make install   pip install the requirements into the python3 on PATH"
	@echo "make lint      ruff, errors only"
	@echo "make run       start the five services in the background (UI on :8000), traces to Sentry"
	@echo "make down      stop them"
	@echo "make ask       send TOPIC=$(TOPIC) to the running app and print what streams back"
	@echo "make logs      tail the service logs"
	@echo "make deploy    deploy the five services to Cloud Run"
	@echo "make url       print the deployed web app's URL"
	@echo "make clean     remove .run, __pycache__ and .ruff_cache"

install:
	python3 -m pip install -r requirements.txt

lint:
	ruff check --select E9,F --ignore F401,F541 .
	@echo "lint OK"

run:
	./run_local.sh up

down:
	./run_local.sh down

ask:
	./ask.sh http://localhost:8000 "$(TOPIC)"

logs:
	tail -n 20 .run/*.log

deploy:
	./deploy.sh

url:
	@gcloud run services describe sentry-course-creator --project $${GOOGLE_CLOUD_PROJECT:-$$(gcloud config get-value project -q)} --region $${REGION:-us-central1} --format='value(status.url)'

clean:
	rm -rf .run .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
