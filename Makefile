.PHONY: init check lint format format-check typecheck deps test check-tests secrets lock-check sync hooks

UV ?= uv

check: lock-check format-check lint typecheck deps test check-tests secrets

sync:
	$(UV) sync --locked

lock-check:
	$(UV) lock --check

format:
	$(UV) run --frozen ruff format .

format-check:
	$(UV) run --frozen ruff format --check .

lint:
	$(UV) run --frozen ruff check .

typecheck:
	$(UV) run --frozen mypy src tests
	$(UV) run --frozen basedpyright

deps:
	$(UV) run --frozen deptry .

test:
	$(UV) run --frozen pytest

check-tests:
	@base=$$(git merge-base origin/main HEAD 2>/dev/null || echo HEAD); \
	fail=0; \
	files=$$({ \
	  git diff --name-only --diff-filter=AM "$$base" -- 'src/*.py'; \
	  git ls-files --others --exclude-standard -- 'src/*.py'; \
	} | sort -u); \
	for f in $$files; do \
	  base_name=$$(basename "$$f"); \
	  [ "$$base_name" = "__init__.py" ] && continue; \
	  stem=$${base_name%.py}; \
	  rel_dir=$$(dirname "$$f" | sed -E 's#^src/[^/]+/?##'); \
	  if [ -n "$$rel_dir" ] && [ -f "tests/$$rel_dir/test_$$stem.py" ]; then \
	    continue; \
	  fi; \
	  if [ -f "tests/test_$$stem.py" ]; then \
	    continue; \
	  fi; \
	  echo "no tests for module $$f (expected tests/$${rel_dir:+$$rel_dir/}test_$$stem.py)"; \
	  fail=1; \
	done; \
	exit $$fail

secrets:
	gitleaks git . --redact --no-banner

hooks:
	git config core.hooksPath .githooks

# One-time rename after creating a repo from the template: make init NAME=my_project
init:
	@echo "$(NAME)" | grep -Eq '^[a-z][a-z0-9_]*$$' || { echo "usage: make init NAME=my_project (lowercase snake_case)"; exit 1; }
	git mv src/base_ai src/$(NAME)
	git grep -lE 'base[_-]ai' -- ':!Makefile' | xargs sed -i -e 's/base_ai/$(NAME)/g' -e 's/base-ai/$(subst _,-,$(NAME))/g'
	$(UV) lock
	$(MAKE) hooks sync
