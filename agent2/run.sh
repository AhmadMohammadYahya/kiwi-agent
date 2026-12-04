#!/bin/sh
# Minimal Lisp runner script (AWK-based)

if [ "$#" -eq 0 ]; then
    echo "Starting micro-lisp REPL (Press Ctrl+C or type (exit) to quit)..."
    exec awk -f lisp.awk -
else
    exec awk -f lisp.awk "$@"
fi
