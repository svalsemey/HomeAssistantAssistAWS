#!/usr/bin/env bash
#
# Build the AWS Lambda deployment package.
#
# Usage: scripts/build_package.sh [OUTPUT.zip]    (default: build/lambda_functions.zip)
#
# The package holds the function code and its dependencies. The dependencies come from
# the hash-pinned lambda_functions/requirements.txt and are installed as wheels built
# for the Lambda runtime, whatever the machine and the Python version running this script.
# Set PYTHON to use another interpreter than python3.

set -euo pipefail

readonly LAMBDA_PYTHON_VERSION="3.12"
readonly LAMBDA_PLATFORM="manylinux2014_x86_64"
readonly PYTHON="${PYTHON:-python3}"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly ROOT_DIR
readonly SOURCE_DIR="${ROOT_DIR}/lambda_functions"
readonly STAGING_DIR="${ROOT_DIR}/build/package"

readonly OUTPUT="${1:-${ROOT_DIR}/build/lambda_functions.zip}"
mkdir -p "$(dirname "${OUTPUT}")"
PACKAGE="$(cd "$(dirname "${OUTPUT}")" && pwd)/$(basename "${OUTPUT}")"
readonly PACKAGE

# The staging directory is rebuilt from scratch; the output may only replace a regular file
rm -rf "${STAGING_DIR:?}"
rm -f "${PACKAGE:?}"
mkdir -p "${STAGING_DIR}/locale"

# Only the files the function reads at run time are shipped
cp "${SOURCE_DIR}/lambda_function.py" "${SOURCE_DIR}"/apl_*.json "${STAGING_DIR}/"
cp "${SOURCE_DIR}"/locale/*.lang "${STAGING_DIR}/locale/"

# Every wheel is checked against the hashes of the lock file. No bytecode is generated:
# AWS advises against shipping __pycache__ folders compiled on another machine.
"${PYTHON}" -m pip install \
  --quiet --disable-pip-version-check --no-deps --no-compile \
  --require-hashes --only-binary=:all: \
  --implementation cp --python-version "${LAMBDA_PYTHON_VERSION}" --platform "${LAMBDA_PLATFORM}" \
  --target "${STAGING_DIR}" --requirement "${SOURCE_DIR}/requirements.txt"

# The command-line entry points of the dependencies are of no use to the function
rm -rf "${STAGING_DIR:?}/bin"

(cd "${STAGING_DIR}" && "${PYTHON}" -m zipfile --create "${PACKAGE}" .)
echo "Built ${PACKAGE}"
