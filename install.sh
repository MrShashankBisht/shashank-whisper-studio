#!/usr/bin/env bash
set -e
mkdir -p .agent/rules .agent/workflows
cp -R agent/rules/* .agent/rules/
cp -R agent/workflows/* .agent/workflows/
echo "Installed Whisper Studio rules and 8-phase workflows into .agent/ successfully."
