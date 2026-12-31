#!/usr/bin/env bash

# script/hooks/test.pre.sh: Spread the tests over several processes, and leave out what a change cannot break
#
# In CI over all logical processors: `-n auto` counts the physical ones, half of what the runner has. Elsewhere three
# processes, and only for the whole suite: starting them takes longer than a few files do. Other options run in one
# process unless they bring their own `-n`.
#
# - script/tests is skipped when a branch only changes paths in APART: those tests read none of them.
# - Tests marked `exhaustive` run when a branch changes a path in EXHAUSTIVE_FOR, and in the weekly run, which also turns
#   asyncio's debug mode on. By hand: script/test -m "" <file>
#
# In CI the ten slowest tests are listed at the end.
#
# Usage: sourced by script/test

APART='^(custom_components|tests|docs/user)/'
EXHAUSTIVE_FOR='^custom_components/.*battery|^tests/blueprints/(test_home_battery|clock\.py)'

if [[ -n ${CI:-} || ${#PYTEST_ARGS[@]} -eq 0 ]]; then
    suite_args=(-n 3 --dist worksteal)
    [[ -z ${CI:-} ]] || suite_args=(-n logical --dist worksteal --durations=10 --durations-min=1)

    if [[ ${GITHUB_EVENT_NAME:-} == schedule ]]; then
        export PYTHONASYNCIODEBUG=1
        suite_args+=(-m "")
    elif base=$(git merge-base "origin/${GITHUB_BASE_REF:-main}" HEAD 2>/dev/null); then
        # Without the list everything runs
        changed=$(git diff --name-only "$base" && git ls-files --others --exclude-standard) || changed=""
        if [[ -n $changed ]] && ! grep -qvE "$APART" <<<"$changed"; then
            # Not --ignore: pytest leaves that aside for a path it was given, which script/test does
            suite_args+=('--ignore-glob=script/tests/*')
            log_info "Skipping script/tests: the branch changes nothing they read"
        fi
        if grep -qE "$EXHAUSTIVE_FOR" <<<"$changed"; then
            suite_args+=(-m "")
            log_info "Running the exhaustive tests too: the branch changes what they cover"
        fi
    fi

    PYTEST_ARGS=("${suite_args[@]}" "${PYTEST_ARGS[@]}")
fi
unset base changed suite_args
