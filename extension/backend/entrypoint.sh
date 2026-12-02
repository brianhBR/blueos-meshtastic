#!/bin/sh
mkdir -p /data/logs
exec python -m meshlink.main "$@"
