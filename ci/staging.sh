#!/usr/bin/env bash
exec bash "$(dirname "$0")/stack.sh" staging "$@"
