#!/bin/sh
# Regenerate constraints.txt: every Python package of the dev and ops sets, pinned exactly.
#
#     make lock
#
# Resolved in python:3.12-slim (the base of every image and the CI runner's Linux), so the
# pins are the ones that get installed. pyproject.toml keeps the ranges a release must
# satisfy; constraints.txt says which exact versions this commit was tested with. The ML
# stack is pinned in pyproject.toml itself (it shapes the trained model), and pip-compile
# keeps those pins. After a change here: run the tests, `make evaluation-check` and the
# end-to-end tests, then commit both files.
set -eu
cd "$(dirname "$0")/.."

IMAGE=python:3.12-slim
PIP_TOOLS=pip-tools==7.7.0
out=$(mktemp)
trap 'rm -f "$out"' EXIT

# The sources go in through stdin, so this works wherever Docker can't mount the checkout.
COPYFILE_DISABLE=1 tar --exclude='__pycache__' -cf - pyproject.toml backend ml workers \
    | docker run --rm -i "$IMAGE" sh -c "
        mkdir /src && cd /src && tar -xf - 2>/dev/null &&
        pip install --quiet --root-user-action=ignore --disable-pip-version-check $PIP_TOOLS >&2 &&
        pip-compile --quiet --no-header --strip-extras --extra dev --extra ops \
            --output-file /tmp/constraints.txt pyproject.toml >&2 &&
        cat /tmp/constraints.txt" > "$out"

{
    echo "# Exact versions of every Python package in the dev and ops sets (generated: make lock)."
    echo "# Used as a constraints file (pip install -c constraints.txt) by make install, CI and"
    echo "# all Python images. Don't edit by hand; scripts/lock_dependencies.sh explains updating."
    # The project itself shows up as "aurora @ file:///src"; it is not a dependency.
    awk '/^aurora @ /{skip=1; next} skip && /^ +#/{next} {skip=0; print}' "$out"
} > constraints.txt
echo "wrote constraints.txt ($(grep -c '==' constraints.txt) packages)"
