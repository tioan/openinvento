#!/bin/sh
# Local only: run the UI tests against a checkout of OpenInvento without changing its branch.
#   e2e/check.sh <checkout> [arguments of playwright test]
# Without node_modules, the checkout gets a link to the ones here for the run; the lockfiles have to match.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
checkout=$(cd "${1:?name a checkout}" && pwd)
shift

export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-${XDG_CACHE_HOME:-$HOME/.cache}/ms-playwright}"
# The virtual environment of the main checkout has the dependencies of the backend.
main=$(dirname "$(git -C "$here" rev-parse --path-format=absolute --git-common-dir)")
export PYTHON="${PYTHON:-$main/backend/.venv/bin/python}"
export E2E_APP_DIR="$checkout"

if [ ! -e "$checkout/frontend/node_modules" ]; then
  ln -s "$here/node_modules" "$checkout/frontend/node_modules"
  trap 'rm "$checkout/frontend/node_modules"' EXIT
fi
cd "$here"
nix shell nixpkgs#nodejs_24 -c sh -c '
  ./node_modules/.bin/playwright install --only-shell chromium && ./node_modules/.bin/playwright test "$@"
' sh "$@"
