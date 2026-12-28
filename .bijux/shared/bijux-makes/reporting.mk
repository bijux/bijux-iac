# Reporting observes explicit native goals; it does not register another gate roster.
BIJUX_GATE_REPORT_SCRIPT ?= $(abspath $(dir $(lastword $(MAKEFILE_LIST))))/scripts/gate_report.py
GATE_TARGETS ?=
GATE_POLICY ?= fail-fast
GATE_JOBS ?= 1
BIJUX_GATE_REPOSITORY_ROOT ?= $(or $(PROJECT_ROOT),$(MONOREPO_ROOT),$(CURDIR))
GATE_REPORT_PATH ?= $(BIJUX_GATE_REPOSITORY_ROOT)/artifacts/gates/$(or $(RUN_ID),local)
GATE_MAKEFILE ?= $(abspath $(firstword $(MAKEFILE_LIST)))
GATE_ASSIGNMENTS_JSON ?= []

.PHONY: gate-plan gate-run
gate-plan gate-run: export BIJUX_GATE_OPERATION = $@
gate-plan gate-run: export BIJUX_GATE_ROOT = $(BIJUX_GATE_REPOSITORY_ROOT)
gate-plan gate-run: export BIJUX_GATE_DIRECTORY = $(CURDIR)
gate-plan gate-run: export BIJUX_GATE_MAKEFILE = $(GATE_MAKEFILE)
gate-plan gate-run: export BIJUX_GATE_MAKE = $(MAKE)
gate-plan gate-run: export BIJUX_GATE_GOALS = $(GATE_TARGETS)
gate-plan gate-run: export BIJUX_GATE_OUTPUT = $(GATE_REPORT_PATH)
gate-plan gate-run: export BIJUX_GATE_POLICY = $(GATE_POLICY)
gate-plan gate-run: export BIJUX_GATE_JOBS = $(GATE_JOBS)
gate-plan gate-run: export BIJUX_GATE_ASSIGNMENTS = $(GATE_ASSIGNMENTS_JSON)
gate-plan gate-run: ## Report explicit GATE_TARGETS through their existing Make entrypoint
	@python3 "$(BIJUX_GATE_REPORT_SCRIPT)" make-entrypoint
