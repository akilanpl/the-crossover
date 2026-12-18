# SAM custom build for CollectorFunction.
# Paths anchor on this Makefile's own location (MAKEFILE_LIST), because SAM
# runs make from a scratch copy of CodeUri, not from the source tree.
HERE := $(dir $(lastword $(MAKEFILE_LIST)))
PROJROOT := $(abspath $(HERE)../../../..)

build-CollectorFunction:
	mkdir -p "$(ARTIFACTS_DIR)/crossover"
	cp $(HERE)handler.py "$(ARTIFACTS_DIR)/"
	cp $(PROJROOT)/crossover/*.py "$(ARTIFACTS_DIR)/crossover/"
