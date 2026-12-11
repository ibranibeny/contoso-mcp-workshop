#!/usr/bin/env bash
# Runs db/vm-setup.sh twice in a clean Ubuntu 24.04 container: the same script Azure Run Command runs on vm-pg01.
# The second run proves the script is safe to repeat.
set -euo pipefail
cd "$(dirname "$0")/../.."
docker run --rm -e PG_READER_PASSWORD=ci-only-vm-password -e ACA_SUBNET_CIDR=10.20.1.0/27 \
  -v "$PWD/db/vm-setup.sh:/vm-setup.sh:ro" ubuntu:24.04 \
  bash -c 'bash /vm-setup.sh && echo "--- second run ---" && bash /vm-setup.sh'
