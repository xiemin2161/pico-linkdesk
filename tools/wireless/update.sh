#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
tools/wireless/build.sh
exec tools/wireless/install.sh
