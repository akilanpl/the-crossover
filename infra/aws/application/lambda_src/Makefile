# SAM custom build for ApiFunction and NotifyFunction.
# Mirrors the operational-ledger packaging fix: deployment must
# consume the generated build template so each artifact contains
# its handler plus crossover/ at the import root.
HERE := $(dir $(lastword $(MAKEFILE_LIST)))
PROJROOT := $(abspath $(HERE)../../../..)

build-ApiFunction:
	mkdir -p "$(ARTIFACTS_DIR)/crossover"
	cp $(HERE)api_handler.py "$(ARTIFACTS_DIR)/"
	cp $(PROJROOT)/crossover/*.py "$(ARTIFACTS_DIR)/crossover/"

build-NotifyFunction:
	mkdir -p "$(ARTIFACTS_DIR)/crossover"
	cp $(HERE)notify_handler.py "$(ARTIFACTS_DIR)/"
	cp $(PROJROOT)/crossover/*.py "$(ARTIFACTS_DIR)/crossover/"

build-EvaluatorFunction:
	mkdir -p "$(ARTIFACTS_DIR)/crossover"
	cp $(HERE)evaluate_handler.py "$(ARTIFACTS_DIR)/"
	cp $(PROJROOT)/crossover/*.py "$(ARTIFACTS_DIR)/crossover/"
