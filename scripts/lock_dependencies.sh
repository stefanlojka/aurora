#!/bin/sh
# Regenerate the Python locks: every package pinned exactly, with the SHA-256 of each of its files.
#
#     make lock                                  # both files, every package at its newest version
#     scripts/lock_dependencies.sh add           # both files, only adding what pyproject.toml now needs
#     scripts/lock_dependencies.sh experiments   # only constraints-experiments.txt
#
# constraints.txt              the dev and ops sets: everything AURORA runs, tests and trains with
# constraints-experiments.txt  what the optional `tracking` (MLflow) and `transformer` extras
#                              add to it, at versions that fit constraints.txt
#
# Resolved in python:3.14-slim (the base of every image and the CI runner's Linux), so the
# pins are the ones that get installed. pyproject.toml keeps the ranges a release must
# satisfy; the locks say which exact versions this commit was tested with. The ML
# stack is pinned in pyproject.toml itself (it shapes the trained model), and pip-compile
# keeps those pins. After a change here: run the tests, `make evaluation-check` and the
# end-to-end tests, then commit all changed files.
set -eu
cd "$(dirname "$0")/.."

IMAGE=python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
PIP_TOOLS=pip-tools==7.7.0
out=$(mktemp)
new=$(mktemp)
trap 'rm -f "$out" "$new"' EXIT

# resolve <pip-compile options>: the pins, into $out. pip-compile keeps the versions it finds in
# the file it writes to, so `add` starts from the present lock.
resolve() {
    # The sources go in through stdin, so this works wherever Docker can't mount the checkout.
    COPYFILE_DISABLE=1 tar --exclude='__pycache__' -cf - pyproject.toml constraints.txt constraints-experiments.txt backend ml workers \
        | docker run --rm -i "$IMAGE" sh -c "
            mkdir /src && cd /src && tar -xf - 2>/dev/null &&
            pip install --quiet --root-user-action=ignore --disable-pip-version-check $PIP_TOOLS >&2 &&
            { [ '$start_from' = none ] || cp '$start_from' /tmp/lock.txt; } &&
            pip-compile --quiet --no-header --strip-extras --generate-hashes $* --output-file /tmp/lock.txt pyproject.toml >&2 &&
            cat /tmp/lock.txt" > "$out"
    # pip-compile warns that the project itself has no hash and that setuptools isn't in the second
    # lock; scripts/install.py installs the first on its own and takes the second from constraints.txt.
    awk '/^# WARNING: /{skip=1} !/^#/{skip=0} !skip && NF' "$out" > "$new"
    cat "$new" > "$out"
}

mode=${1:-all}
case $mode in all | add | experiments) ;; *) echo "unknown mode: $mode" >&2; exit 2 ;; esac

start_from=none
if [ "$mode" != experiments ]; then
    [ "$mode" = all ] || start_from=constraints.txt
    # With the build backend: scripts/install.py builds the project under this lock, so
    # setuptools is pinned as well.
    resolve --extra dev --extra ops --all-build-deps --allow-unsafe
    {
        echo "# Exact versions of every Python package in the dev and ops sets (generated: make lock)."
        echo "# Used by scripts/install.py, which make install, CI and all Python images run."
        echo "# Don't edit by hand; scripts/lock_dependencies.sh explains updating."
        # The project itself shows up as "aurora @ file:///src"; it is not a dependency.
        awk '/^aurora @ /{skip=1; next} skip && /^ +#/{next} {skip=0; print}' "$out"
    } > "$new"
    cat "$new" > constraints.txt # only when complete: an interrupted run leaves the old lock
    echo "wrote constraints.txt ($(grep -c '==' constraints.txt) packages)"
fi

start_from=none
[ "$mode" != add ] || start_from=constraints-experiments.txt
resolve --constraint constraints.txt --extra tracking --extra transformer
{
    echo "# What the optional tracking and transformer extras add to constraints.txt (generated: make lock)."
    echo "# Used together with it, for example: python scripts/install.py --editable dev tracking"
    echo "# Don't edit by hand; scripts/lock_dependencies.sh explains updating."
    # Without the packages constraints.txt has already, so that each version is written once.
    awk 'FNR == NR {if ($0 ~ /^[A-Za-z0-9]/) {split($0, pin, "=="); known[pin[1]] = 1}; next}
        /^[A-Za-z0-9]/ {split($0, pin, "=="); skip = /^aurora @ / || (pin[1] in known)}
        !skip' constraints.txt "$out"
} > "$new"
cat "$new" > constraints-experiments.txt
echo "wrote constraints-experiments.txt ($(grep -c '==' constraints-experiments.txt) packages)"
