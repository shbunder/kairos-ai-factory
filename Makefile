.PHONY: check fmt test install

check: ## everything that must pass
	uv run ruff format --check src tests plugin
	uv run ruff check src tests plugin
	uv run pyrefly check src
	for file in src/kairos/web/js/*.js; do node --check --input-type=module < $$file || exit 1; done
	! grep -rnE '^(<{7}|\|{7}|={7}|>{7})( |$$)' --include='*.js' --include='*.css' --include='*.html' src/kairos/web
	KAIROS_CHROME_REQUIRED=1 uv run pytest

fmt:
	uv run ruff format src tests plugin
	uv run ruff check --fix src tests plugin

test:
	uv run pytest

install: ## puts this version on this machine and starts it again, if it runs here
	uv tool install --force --reinstall-package kairos .
	systemctl --user try-restart kairos-hub kairos-runner
