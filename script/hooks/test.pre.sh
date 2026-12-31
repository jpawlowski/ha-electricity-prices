#!/usr/bin/env bash

# script/hooks/test.pre.sh: Spread the tests over several processes
#
# In CI over all logical processors: `-n auto` counts the physical ones, half of what the runner has. Elsewhere three
# processes, and only for the whole suite: starting them takes longer than a few files do. Other options run in one
# process unless they bring their own `-n`.
#
# The weekly run also turns asyncio's debug mode on, which finds calls into the event loop from a wrong thread.
#
# Usage: sourced by script/test

if [[ -n ${CI:-} ]]; then
    PYTEST_ARGS=(-n logical --dist worksteal "${PYTEST_ARGS[@]}")
    if [[ ${GITHUB_EVENT_NAME:-} == schedule ]]; then
        export PYTHONASYNCIODEBUG=1
    fi
elif [[ ${#PYTEST_ARGS[@]} -eq 0 ]]; then
    PYTEST_ARGS=(-n 3 --dist worksteal)
fi
