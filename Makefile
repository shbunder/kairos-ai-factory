.PHONY: check browser fmt test install back land deploy-dev deploy-prod

check: ## everything that must pass, one check at a time on a machine; KAIROS_TEST_WORKERS sets the workers
	python3 scripts/check.py

browser: ## puts the Chromium of the page tests in a folder of Kairos's own, without sudo; does nothing when it is there
	python3 scripts/browser.py

fmt:
	uv run ruff format src tests plugin scripts
	uv run ruff check --fix src tests plugin scripts

test:
	uv run pytest

install: ## puts this version on this machine and starts it again: only what is on origin/main, checked; waits for sessions in a turn (ARGS="--wait 30 --go-on")
	python3 scripts/install.py install $(ARGS)

land: ## puts reviewed branches on main: merged onto the newest main, checked, pushed. make land BRANCHES="story/a"
	python3 scripts/land.py $(BRANCHES)

back: ## puts the version before the last install back, and starts it again; the data stays as it is
	python3 scripts/install.py back

deploy-dev: ## the newest commit of origin/main on the dev hub: built, started, answered; the hub from before comes back when it fails
	python3 scripts/deploy.py dev

deploy-prod: ## owner only, by hand: the image dev runs goes live, and the runner here is put on the same commit (ARGS="--wait 10 --go-on")
	python3 scripts/deploy.py prod $(ARGS)
