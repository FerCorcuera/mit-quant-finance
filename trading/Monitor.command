#!/bin/zsh
cd "${0:A:h}" || exit 1
../.venv/bin/python -B -m src.monitor --rounds 2
echo "Press Enter to close"
read
