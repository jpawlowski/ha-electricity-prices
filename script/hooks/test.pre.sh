#!/usr/bin/env bash

# script/hooks/test.pre.sh: Spread the tests over all processors in CI
#
# One process takes close to the job's limit of 30 minutes there.
#
# Usage: sourced by script/test

if [[ -n ${CI:-} ]]; then
    PYTEST_ARGS=(-n auto "${PYTEST_ARGS[@]}")
fi
