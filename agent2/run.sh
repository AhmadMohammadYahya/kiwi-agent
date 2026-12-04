#!/bin/sh
# micro-lisp: minimal Lisp runner
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"

if [ "$#" -eq 0 ]; then
    exec awk -v REPL=1 -f "$DIR/lisp.awk"
fi

case "$1" in
    -i|--repl)
        exec awk -v REPL=1 -f "$DIR/lisp.awk"
        ;;
    -t|--test)
        echo "Running micro-lisp test suite..."
        exec awk -f "$DIR/lisp.awk" "$DIR/examples/tests.lisp"
        ;;
    -d|--demo)
        echo "Running micro-lisp functional demo..."
        exec awk -f "$DIR/lisp.awk" "$DIR/examples/demo.lisp"
        ;;
    -h|--help)
        echo "Usage: ./run.sh [OPTIONS] [FILE.lisp]"
        echo ""
        echo "Options:"
        echo "  (no args)     Start interactive REPL"
        echo "  -i, --repl    Start interactive REPL"
        echo "  -t, --test    Run built-in test suite"
        echo "  -d, --demo    Run functional demonstration"
        echo "  -h, --help    Show this help message"
        exit 0
        ;;
    *)
        exec awk -f "$DIR/lisp.awk" "$@"
        ;;
esac
