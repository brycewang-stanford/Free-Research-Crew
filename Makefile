PYTHON ?= python3
SAFETY_ROOTS ?= skills
SAFETY_MAX_FINDINGS ?= 50
SAFETY_CONTEXT ?=
SITE_HOST ?= 127.0.0.1
SITE_PORT ?= 8765

.PHONY: find check check-serial repo-check docs-check catalog catalog-check index index-check site-check site-js-check serve-site count-skills safety-scan safety-report safety-report-check quality-report quality-report-check frontmatter-report frontmatter-report-check maturity-report maturity-report-check starter-kits starter-kits-check health-report py-compile shell-check test

# Every check only reads the tree, so they can run side by side. `make check`
# runs them in parallel (~10s instead of ~30s on an 8-core laptop); output may
# interleave, so use `make check-serial` to read one failure in order.
CHECK_TARGETS := py-compile shell-check test repo-check docs-check catalog-check index-check site-check site-js-check safety-report-check quality-report-check frontmatter-report-check maturity-report-check starter-kits-check count-skills
JOBS ?= $(shell getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)

check:
	@$(MAKE) --no-print-directory -j$(JOBS) $(CHECK_TARGETS)
	@echo "make check: all $(words $(CHECK_TARGETS)) checks passed"

check-serial: $(CHECK_TARGETS)

repo-check:
	$(PYTHON) scripts/check-repo.py

docs-check:
	$(PYTHON) tools/check_docs.py

catalog:
	$(PYTHON) tools/build_catalog.py
	$(PYTHON) tools/build_index.py

catalog-check:
	$(PYTHON) tools/build_catalog.py --check

index:
	$(PYTHON) tools/build_index.py

index-check:
	$(PYTHON) tools/build_index.py --check

site-check:
	$(PYTHON) tools/check_site.py

site-js-check:
	@if command -v node >/dev/null 2>&1; then \
		for file in site/*.js; do node --check "$$file"; done; \
	else \
		echo "node not installed; skipped site/*.js syntax check"; \
	fi

# make find Q="difference in differences" [ARGS="--limit 5 --tag causal-inference"]
find:
	@$(PYTHON) tools/find_skills.py $(Q) $(ARGS)

serve-site:
	@echo "Serving http://$(SITE_HOST):$(SITE_PORT)/site/"
	$(PYTHON) -m http.server $(SITE_PORT) --bind $(SITE_HOST)

count-skills:
	./scripts/count-skills.sh

safety-scan:
	$(PYTHON) scripts/scan-skill-safety.py $(SAFETY_ROOTS) --max-findings $(SAFETY_MAX_FINDINGS) --fail-on none $(if $(SAFETY_CONTEXT),--context $(SAFETY_CONTEXT))

safety-report:
	$(PYTHON) tools/build_safety_report.py

safety-report-check:
	$(PYTHON) tools/build_safety_report.py --check

quality-report:
	$(PYTHON) tools/build_quality_report.py

quality-report-check:
	$(PYTHON) tools/build_quality_report.py --check

frontmatter-report:
	$(PYTHON) tools/check_frontmatter.py

frontmatter-report-check:
	$(PYTHON) tools/check_frontmatter.py --check

maturity-report:
	$(PYTHON) tools/build_maturity_report.py

maturity-report-check:
	$(PYTHON) tools/build_maturity_report.py --check

starter-kits:
	$(PYTHON) tools/build_starter_kits.py

starter-kits-check:
	$(PYTHON) tools/build_starter_kits.py --check

health-report:
	$(PYTHON) scripts/check-submodule-health.py

py-compile:
	@# every tracked first-party Python file, so a new script cannot be left out
	$(PYTHON) -m py_compile $$(git ls-files 'scripts/*.py' 'tools/*.py' 'crew/*.py' 'tests/*.py' 'assets/*.py' 'docs/*.py')

shell-check:
	@for file in setup.sh scripts/count-skills.sh; do \
		bash -n "$$file"; \
	done

test:
	@# -b: a passing test's output is hidden, a failing one's is shown with its traceback
	$(PYTHON) -m unittest discover -b -s tests
