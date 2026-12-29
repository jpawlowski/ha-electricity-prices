# shellcheck shell=bash
# script/hooks/develop.pre.sh: Development-only switches of this integration
#
# ELECTRICITY_PRICES_DEV=1 registers the debug_clear_tomorrow action (service_actions/debug_clear_tomorrow.py), which drops
# tomorrow's prices to test the afternoon polling. It never exists outside the development instance.

export ELECTRICITY_PRICES_DEV="${ELECTRICITY_PRICES_DEV:-1}"
