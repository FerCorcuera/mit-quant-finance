#!/bin/zsh
cd "${0:A:h}"
export PATH="/opt/homebrew/bin:$PATH"
python3 -u bot.py
