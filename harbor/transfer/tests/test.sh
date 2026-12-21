#!/bin/sh
set -eu
mkdir -p /logs/verifier
python -I -B /tests/grade.py
