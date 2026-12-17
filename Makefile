# /!\ /!\ /!\ /!\ /!\ /!\ /!\ DISCLAIMER /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\
#
# This Makefile is only meant to be used for DEVELOPMENT purpose as we are
# changing the user id that will run in the container.
#
# PLEASE DO NOT USE IT FOR YOUR CI/PRODUCTION/WHATEVER...
#
# /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\ /!\
#
# Note to developers:
#
# While editing this file, please respect the following statements:
#
# 1. Every variable should be defined in the ad hoc VARIABLES section with a
#    relevant subsection
# 2. Every new rule should be defined in the ad hoc RULES section with a
#    relevant subsection depending on the targeted service
# 3. Rules should be sorted alphabetically within their section
# 4. When a rule has multiple dependencies, you should:
#    - duplicate the rule name to add the help string (if required)
#    - write one dependency per line to increase readability and diffs
# 5. .PHONY rule statement should be written after the corresponding rule
# ==============================================================================
# VARIABLES

ESC := $(shell printf '\033')
BOLD := $(ESC)[1m
RESET := $(ESC)[0m
GREEN := $(ESC)[1;32m


# -- Database

DB_HOST            = postgresql
DB_PORT            = 5432

# -- Docker
# Get the current user ID to use for docker run and docker exec commands
DOCKER_UID          = $(shell id -u)
DOCKER_GID          = $(shell id -g)
DOCKER_USER         = $(DOCKER_UID):$(DOCKER_GID)
COMPOSE                  = DOCKER_USER=$(DOCKER_USER) docker compose
COMPOSE_EXEC             = $(COMPOSE) exec
COMPOSE_EXEC_APP         = $(COMPOSE_EXEC) app-dev
COMPOSE_RUN              = $(COMPOSE) run --rm
COMPOSE_RUN_APP          = $(COMPOSE_RUN) app-dev
COMPOSE_RUN_LINT_BACK    = $(COMPOSE_RUN) --no-deps app-dev
COMPOSE_RUN_LINT_AGENTS  = $(COMPOSE_RUN) --no-deps multi-user-transcriber-dev
COMPOSE_RUN_LINT_SUMMARY = $(COMPOSE_RUN) --no-deps app-summary-dev
COMPOSE_RUN_CROWDIN      = $(COMPOSE_RUN) crowdin crowdin
WAIT_DB                  = @$(COMPOSE_RUN) dockerize -wait tcp://$(DB_HOST):$(DB_PORT) -timeout 60s

# -- Backend
MANAGE              = $(COMPOSE_RUN_APP) python manage.py
MAIL_NPM            = $(COMPOSE_RUN) -w /app/src/mail node npm

# -- Linters
LINT_RUFF_FORMAT    = ruff format .
LINT_RUFF_CHECK     = ruff check . --fix
LINT_PYLINT         = pylint meet demo core
LINT_BACK           = echo 'lint:ruff-format started…' && $(LINT_RUFF_FORMAT) \
  && echo 'lint:ruff-check started…' && $(LINT_RUFF_CHECK) \
  && echo 'lint:pylint started…' && $(LINT_PYLINT)
LINT_AGENTS         = echo 'lint:ruff-format started…' && $(LINT_RUFF_FORMAT) \
  && echo 'lint:ruff-check started…' && $(LINT_RUFF_CHECK)
LINT_SUMMARY        = echo 'lint:ruff-format started…' && $(LINT_RUFF_FORMAT) \
  && echo 'lint:ruff-check started…' && $(LINT_RUFF_CHECK)

# -- Frontend
PATH_FRONT          = ./src/frontend
PATH_FRONT_TOOLS    = ./src/frontend-tools

# -- Frontend tools / processor benchmark
# Chrome launched with the GPU off, for the processor benchmark.
# Override the binary with e.g. `make run-frontend-tools-nogpu CHROME=chromium`.
CHROME_MACOS        = /Applications/Google Chrome.app/Contents/MacOS/Google Chrome
CHROME              = $(shell test -x "$(CHROME_MACOS)" && echo "$(CHROME_MACOS)" \
  || command -v google-chrome || command -v chromium || command -v chromium-browser)
BENCH_URL          ?= http://localhost:3001/
# A throwaway profile is mandatory, not cosmetic: if Chrome is already running
# with the default profile, a second launch just opens a tab in the existing
# process and --disable-gpu is silently ignored.
BENCH_NOGPU_PROFILE = $(shell printf '%s' "$${TMPDIR:-/tmp}")/meet-bench-nogpu

# -- Storage
GARAGE_BUCKET       = meet-media-storage
STORAGE_FOLDERS     = recordings transcripts summaries
STORAGE_DIRS        = $(addprefix data/,$(STORAGE_FOLDERS))
COMPOSE_RUN_AWS     = $(COMPOSE_RUN) --user $(DOCKER_USER)
AWS_CLI             = garage-cors --endpoint-url=http://garage:9000
# Extensions listed in each folder (skips the Egress manifests in recordings/)
recordings_EXTENSIONS  = mp4 ogg
transcripts_EXTENSIONS = json
summaries_EXTENSIONS   = txt
# $(1): folder. Lists its objects with a known extension, most recent first
storage_list        = s3api list-objects-v2 --bucket $(GARAGE_BUCKET) \
  --prefix $(1)/
storage_query       = reverse(sort_by(Contents[?$(foreach ext,$($(1)_EXTENSIONS), \
  ends_with(Key, `".$(ext)"`) ||) `false`] || `[]`, &LastModified))

# ==============================================================================
# RULES

default: help

data/media:
	@mkdir -p data/media

$(STORAGE_DIRS):
	@mkdir -p $@

data/static:
	@mkdir -p data/static

# -- Project

create-env-files: ## Copy the dist env files to env files
create-env-files: \
	env.d/development/common \
	env.d/development/garage \
	env.d/development/crowdin \
	env.d/development/postgresql \
	env.d/development/kc_postgresql \
	env.d/development/summary \
	env.d/development/kube-secret \
	env.d/development/multi_user_transcriber \
	env.d/development/metadata_collector
.PHONY: create-env-files

bootstrap: ## Prepare Docker images for the project
bootstrap: \
	data/media \
	data/static \
	create-env-files \
	build \
	migrate \
	demo \
	back-i18n-compile \
	mails-install \
	mails-build \
	run
.PHONY: bootstrap

# -- Docker/compose
build: ## build the project containers
	@$(MAKE) build-backend
	@$(MAKE) build-frontend
	@$(MAKE) build-agents
.PHONY: build

build-backend: ## build the app-dev container
	@$(COMPOSE) build app-dev
.PHONY: build-backend


build-frontend: ## build the frontend container
	@$(COMPOSE) build frontend
.PHONY: build-frontend

build-agents: ## build the multi-user-transcriber agent container
	@$(COMPOSE) build multi-user-transcriber-dev
.PHONY: build-agents

down: ## stop and remove containers, networks, images, and volumes
	@$(COMPOSE) down
.PHONY: down

logs: ## display app-dev logs (follow mode)
	@$(COMPOSE) logs -f app-dev
.PHONY: logs

run-backend: ## start only the backend application and all needed services
	@$(COMPOSE) up --force-recreate -d celery-dev --remove-orphans
	@$(COMPOSE) up --force-recreate -d nginx
	@$(COMPOSE) up -d livekit
	@echo "Wait for postgresql to be up..."
	@$(WAIT_DB)
.PHONY: run-backend

run-summary: ## start only the summary application and all needed services
	@$(COMPOSE) up --force-recreate -d celery-summary-transcribe
	@$(COMPOSE) up --force-recreate -d celery-summary-summarize
.PHONY: run-summary

run-agents: ## start the LiveKit agents (opt-in, see docs/contributing/develop.md)
	@$(MAKE) run-agent-multi-user-transcriber
	@$(MAKE) run-agent-metadata-collector
.PHONY: run-agents

run-agent-multi-user-transcriber: ## start the LiveKit agents (multi users transcriber)
	@$(COMPOSE) up --force-recreate -d multi-user-transcriber-dev
.PHONY: run-agent-multi-user-transcriber

run-agent-metadata-collector: ## start the LiveKit agents (metadata collector)
	@$(COMPOSE) up --force-recreate -d metadata-collector-dev
.PHONY: run-agent-metadata-collector

run:
run: ## start the wsgi (production) and development server
	@$(MAKE) run-backend
	@$(MAKE) run-summary
	@$(COMPOSE) up --force-recreate -d frontend
.PHONY: run

status: ## an alias for "docker compose ps"
	@$(COMPOSE) ps
.PHONY: status

stop: ## stop the development server using Docker
	@$(COMPOSE) stop
.PHONY: stop

# -- Front

frontend-development-install: ## install the frontend locally
	cd $(PATH_FRONT) && npm i
.PHONY: frontend-development-install

frontend-lint: ## run the frontend linter
	cd $(PATH_FRONT) && npm run lint
.PHONY: frontend-lint

frontend-format: ## run the frontend format
	cd $(PATH_FRONT) && npm run format
.PHONY: frontend-format

run-frontend-development: ## run the frontend in development mode
	@$(COMPOSE) stop frontend
	cd $(PATH_FRONT) && npm run dev
.PHONY: run-frontend-development

frontend-tools-install: ## install the frontend tools locally
	cd $(PATH_FRONT_TOOLS) && npm install
.PHONY: frontend-tools-install

frontend-tools-test: ## run the frontend tools unit tests
	cd $(PATH_FRONT_TOOLS) && npm run test
.PHONY: frontend-tools-test

run-frontend-tools: ## run the frontend tools (processor benchmark) on port 3001
	cd $(PATH_FRONT_TOOLS) && npm run dev
.PHONY: run-frontend-tools

run-frontend-tools-nogpu: ## open the processor benchmark in Chrome with the GPU disabled
	@test -n "$(CHROME)" || { \
		echo "$(BOLD)Chrome not found.$(RESET) Pass one, e.g. make run-frontend-tools-nogpu CHROME=chromium"; \
		exit 1; \
	}
	@curl -sSf -o /dev/null $(BENCH_URL) || { \
		echo "$(BOLD)Nothing on $(BENCH_URL).$(RESET) Start it first: make run-frontend-tools"; \
		exit 1; \
	}
	@echo "$(GREEN)Launching Chrome with --disable-gpu$(RESET)"
	@echo "Throwaway profile at $(BENCH_NOGPU_PROFILE) — you will be asked for camera access again."
	@echo "The benchmark's specs panel should report software rendering; if it does not, the flag did not take."
	@"$(CHROME)" \
		--disable-gpu \
		--enable-unsafe-swiftshader \
		--enable-precise-memory-info \
		--user-data-dir="$(BENCH_NOGPU_PROFILE)" \
		--no-first-run \
		--no-default-browser-check \
		"$(BENCH_URL)"
.PHONY: run-frontend-tools-nogpu

# -- Backend

demo: ## flush db then create a demo for load testing purpose
	@$(MAKE) resetdb
	@$(MANAGE) create_demo
.PHONY: demo

lint: ## lint all python sources (back-end, agents, summary)
	@$(MAKE) lint-back
	@$(MAKE) lint-agents
	@$(MAKE) lint-summary
.PHONY: lint

lint-back: ## lint back-end python sources
	@$(COMPOSE_RUN_LINT_BACK) sh -c "$(LINT_BACK)"
.PHONY: lint-back

lint-agents: ## lint agents python sources
	@$(COMPOSE_RUN_LINT_AGENTS) sh -c "$(LINT_AGENTS)"
.PHONY: lint-agents

lint-summary: ## lint summary python sources
	@$(COMPOSE_RUN_LINT_SUMMARY) sh -c "$(LINT_SUMMARY)"
.PHONY: lint-summary

lint-ruff-format: ## format back-end python sources with ruff
	@echo 'lint:ruff-format started…'
	@$(COMPOSE_RUN_LINT_BACK) $(LINT_RUFF_FORMAT)
.PHONY: lint-ruff-format

lint-ruff-check: ## lint back-end python sources with ruff
	@echo 'lint:ruff-check started…'
	@$(COMPOSE_RUN_LINT_BACK) $(LINT_RUFF_CHECK)
.PHONY: lint-ruff-check

lint-pylint: ## lint back-end python sources with pylint only on changed files from main
	@echo 'lint:pylint started…'
	@$(COMPOSE_RUN_LINT_BACK) $(LINT_PYLINT)
.PHONY: lint-pylint

test: ## run project tests; pass extra pytest args via ARGS, e.g. `make test ARGS="-vv"`
	@args="$(ARGS) $(filter-out $@,$(MAKECMDGOALS))" && \
	$(MAKE) test-back-parallel ARGS="$${args}" && \
	$(MAKE) test-summary ARGS="$${args}" && \
	$(MAKE) test-frontend
.PHONY: test

test-back: ## run back-end tests (pass extra pytest args via ARGS)
	@args="$(ARGS) $(filter-out $@,$(MAKECMDGOALS))" && \
	bin/pytest $${args}
.PHONY: test-back

test-back-parallel: ## run all back-end tests in parallel (pass extra pytest args via ARGS)
	@args="$(ARGS) $(filter-out $@,$(MAKECMDGOALS))" && \
	bin/pytest -n auto $${args}
.PHONY: test-back-parallel

test-summary: ## run summary tests (pass extra pytest args via ARGS)
	@args="$(ARGS) $(filter-out $@,$(MAKECMDGOALS))" && \
	bin/pytest-summary $${args}
.PHONY: test-summary

test-frontend: ## run the frontend unit tests
	cd $(PATH_FRONT) && npm test
.PHONY: test-frontend

makemigrations:  ## run django makemigrations for the Meet project.
	@echo "$(BOLD)Running makemigrations$(RESET)"
	@$(COMPOSE) up -d postgresql
	@$(WAIT_DB)
	@$(MANAGE) makemigrations
.PHONY: makemigrations

migrate:  ## run django migrations for the Meet project.
	@echo "$(BOLD)Running migrations$(RESET)"
	@$(COMPOSE) up -d postgresql
	@$(WAIT_DB)
	@$(MANAGE) migrate
.PHONY: migrate

superuser: ## Create an admin superuser with password "admin"
	@echo "$(BOLD)Creating a Django superuser$(RESET)"
	@$(MANAGE) createsuperuser --email admin@example.com --password admin
.PHONY: superuser

back-i18n-compile: ## compile the gettext files
	@$(MANAGE) compilemessages --ignore=".venv/**/*"
.PHONY: back-i18n-compile

back-i18n-generate: ## create the .pot files used for i18n
	@$(MANAGE) makemessages -a --keep-pot
.PHONY: back-i18n-generate

shell: ## connect to database shell
	@$(MANAGE) shell #_plus
.PHONY: dbshell

# -- Database

dbshell: ## connect to database shell
	@$(COMPOSE_EXEC_APP) python manage.py dbshell
.PHONY: dbshell

resetdb: FLUSH_ARGS ?=
resetdb: ## flush database and create a superuser "admin"
	@echo "$(BOLD)Flush database$(RESET)"
	@$(MANAGE) flush $(FLUSH_ARGS)
	@${MAKE} superuser
.PHONY: resetdb

env.d/development/common:
	cp -n env.d/development/common.dist env.d/development/common

env.d/development/postgresql:
	cp -n env.d/development/postgresql.dist env.d/development/postgresql

env.d/development/kc_postgresql:
	cp -n env.d/development/kc_postgresql.dist env.d/development/kc_postgresql

env.d/development/summary:
	cp -n env.d/development/summary.dist env.d/development/summary

env.d/development/kube-secret:
	cp -n env.d/development/kube-secret.dist env.d/development/kube-secret

env.d/development/garage:
	sed "s/^GARAGE_RPC_SECRET=.*/GARAGE_RPC_SECRET=$$(openssl rand -hex 32)/" \
		env.d/development/garage.dist > env.d/development/garage

env.d/development/multi_user_transcriber:
	cp -n env.d/development/multi_user_transcriber.dist env.d/development/multi_user_transcriber

env.d/development/metadata_collector:
	cp -n env.d/development/metadata_collector.dist env.d/development/metadata_collector

# -- Storage

recordings-download-latest: ## download the latest recording from Garage into data/recordings
transcripts-download-latest: ## download the latest transcript from Garage into data/transcripts
summaries-download-latest: ## download the latest summary from Garage into data/summaries
$(STORAGE_FOLDERS:%=%-download-latest): %-download-latest: data/%
	@key=$$($(COMPOSE_RUN_AWS) -T $(AWS_CLI) $(call storage_list,$*) \
		--query '$(call storage_query,$*)[0].Key' --output text) && \
	if [ "$$key" = "None" ]; then echo "No $* found"; exit 1; fi && \
	$(COMPOSE_RUN_AWS) --volume $(CURDIR)/data/$*:/aws/data/$* \
		$(AWS_CLI) s3 cp "s3://$(GARAGE_BUCKET)/$$key" data/$*/
.PHONY: $(STORAGE_FOLDERS:%=%-download-latest)

recordings-list: ## list recordings stored in Garage, most recent first
transcripts-list: ## list transcripts stored in Garage, most recent first
summaries-list: ## list summaries stored in Garage, most recent first
$(STORAGE_FOLDERS:%=%-list): %-list:
	@$(COMPOSE_RUN_AWS) $(AWS_CLI) $(call storage_list,$*) \
		--query '$(call storage_query,$*)[].{Date: LastModified, Key: Key, "Size (bytes)": Size}' \
		--output table
.PHONY: $(STORAGE_FOLDERS:%=%-list)

# -- Internationalization

env.d/development/crowdin:
	cp -n env.d/development/crowdin.dist env.d/development/crowdin

crowdin-download: ## Download translated message from Crowdin
	@$(COMPOSE_RUN_CROWDIN) download -c crowdin/config.yml
.PHONY: crowdin-download

crowdin-download-sources: ## Download sources from Crowdin
	@$(COMPOSE_RUN_CROWDIN) download sources -c crowdin/config.yml
.PHONY: crowdin-download-sources

crowdin-upload: ## Upload source translations to Crowdin
	@$(COMPOSE_RUN_CROWDIN) upload sources -c crowdin/config.yml
.PHONY: crowdin-upload

crowdin-upload-translations: ## Upload translations to Crowdin
	@$(COMPOSE_RUN_CROWDIN) upload translations -c crowdin/config.yml
.PHONY: crowdin-upload-translations

i18n-compile: ## compile all translations
i18n-compile: \
	back-i18n-compile
.PHONY: i18n-compile

i18n-generate: ## create the .pot files and extract frontend messages
i18n-generate: \
	back-i18n-generate \
	frontend-i18n-generate
.PHONY: i18n-generate

i18n-download-and-compile: ## download all translated messages and compile them to be used by all applications
i18n-download-and-compile: \
  crowdin-download \
  i18n-compile
.PHONY: i18n-download-and-compile

i18n-generate-and-upload: ## generate source translations for all applications and upload them to Crowdin
i18n-generate-and-upload: \
  i18n-generate \
  crowdin-upload
.PHONY: i18n-generate-and-upload


# -- Mail generator

mails-build: ## Convert mjml files to html and text
	@$(MAIL_NPM) run build
.PHONY: mails-build

mails-build-html-to-plain-text: ## Convert html files to text
	@$(MAIL_NPM) run build-html-to-plain-text
.PHONY: mails-build-html-to-plain-text

mails-build-mjml-to-html:	## Convert mjml files to html and text
	@$(MAIL_NPM) run build-mjml-to-html
.PHONY: mails-build-mjml-to-html

mails-install: ## install the mail generator
	@$(MAIL_NPM) install
.PHONY: mails-install


# -- Misc
clean: ## restore repository state as it was freshly cloned
	git clean -idx
.PHONY: clean

help:
	@echo "$(BOLD)Meet Makefile"
	@echo "Please use 'make $(BOLD)target$(RESET)' where $(BOLD)target$(RESET) is one of:"
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(firstword $(MAKEFILE_LIST)) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "$(GREEN)%-30s$(RESET) %s\n", $$1, $$2}'
.PHONY: help

frontend-i18n-extract: ## Check the frontend code and generate missing translations keys in translation files
	cd $(PATH_FRONT) && npm run i18n:extract
.PHONY: frontend-i18n-extract

frontend-i18n-generate: ## Generate the frontend json files used for Crowdin
frontend-i18n-generate: \
	crowdin-download-sources \
	frontend-i18n-extract
.PHONY: frontend-i18n-generate

# -- K8S
build-k8s-cluster: ## build the kubernetes cluster using kind
build-k8s-cluster: \
    env.d/development/kube-secret \
    ./bin/start-kind.sh
.PHONY: build-k8s-cluster

start-tilt-keycloak: ## start the kubernetes cluster using kind, without Pro Connect for authentication, use keycloak
	DEV_ENV=dev-keycloak tilt up --namespace=meet -f ./bin/Tiltfile
.PHONY: build-k8s-cluster

start-tilt-dinum: ## start the kubernetes cluster using kind, without Pro Connect for authentication, but with DINUM styles
	DEV_ENV=dev-dinum tilt up --namespace=meet -f ./bin/Tiltfile
.PHONY: build-k8s-cluster
