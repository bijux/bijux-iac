ROOT_MAKEFILE_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))

include $(ROOT_MAKEFILE_DIR)/bijux-std.mk

TERRAFORM_ROOT := infra/github/repository-rulesets
PYTHON_CACHE_ROOT := $(CURDIR)/artifacts/python/pycache

BIJUX_FMT_TARGETS += terraform-format-check
BIJUX_LINT_TARGETS += contract-tests terraform-validate
BIJUX_TEST_TARGETS += contract-tests
BIJUX_DOCTOR_TARGETS += repository-tools
BIJUX_CI_PR_TARGETS += fmt lint test bijux-std-checks
BIJUX_HELP_TARGETS += live-audit producer-audit
BIJUX_HELP_live-audit := Compare inventory with live GitHub governance
BIJUX_HELP_producer-audit := Verify accepted required-check producers without writes

BIJUX_MAKE_COMPONENTS :=
include $(CURDIR)/.bijux/shared/bijux-makes/bijux.mk

.PHONY: \
	contract-tests \
	inventory-check \
	live-audit \
	producer-audit \
	python-syntax-check \
	repository-tools \
	terraform-format-check \
	terraform-init \
	terraform-inputs \
	terraform-validate \
	tfvars-check

contract-tests: inventory-check tfvars-check python-syntax-check ## Verify repository governance contracts
	@PYTHONPYCACHEPREFIX="$(PYTHON_CACHE_ROOT)" \
		python3 -m unittest discover -s tests -t . -p 'test_*.py'

inventory-check: ## Validate the complete repository governance inventory
	@PYTHONPYCACHEPREFIX="$(PYTHON_CACHE_ROOT)" \
		python3 -m scripts.inventory.validate

tfvars-check: ## Verify committed Terraform inputs match the inventory
	@PYTHONPYCACHEPREFIX="$(PYTHON_CACHE_ROOT)" \
		python3 -m scripts.terraform.render --check

python-syntax-check: ## Compile repository-owned Python without source-tree caches
	@mkdir -p "$(PYTHON_CACHE_ROOT)"
	@PYTHONPYCACHEPREFIX="$(PYTHON_CACHE_ROOT)" \
		python3 -m compileall -q scripts

live-audit: ## Compare inventory with live GitHub governance
	@PYTHONPYCACHEPREFIX="$(PYTHON_CACHE_ROOT)" \
		python3 -m scripts.github.audit

producer-audit: ## Retain accepted required-check producer evidence without writes
	@PYTHONPYCACHEPREFIX="$(PYTHON_CACHE_ROOT)" \
		python3 -m scripts.github.checks

terraform-format-check: ## Verify Terraform source formatting
	@terraform -chdir="$(TERRAFORM_ROOT)" fmt -check -recursive

terraform-inputs: ## Prepare an isolated copy of the governed Terraform inputs
	@PYTHONPYCACHEPREFIX="$(PYTHON_CACHE_ROOT)" python3 -m scripts.terraform.workspace prepare

terraform-init: ## Initialize locked providers in a fresh isolated execution
	@PYTHONPYCACHEPREFIX="$(PYTHON_CACHE_ROOT)" python3 -m scripts.terraform.workspace init

terraform-validate: ## Validate the managed module in a fresh isolated execution
	@PYTHONPYCACHEPREFIX="$(PYTHON_CACHE_ROOT)" python3 -m scripts.terraform.workspace validate

repository-tools: ## Verify required governance tools are installed
	@command -v python3 >/dev/null
	@command -v bash >/dev/null
	@command -v terraform >/dev/null
