#!/bin/sh
# Runs the frontend checks in a container, like the CI does.
#
#   docker/test-frontend.sh               translations, ESLint, script tests and the production build
#   docker/test-frontend.sh translations  translation files, and the tests of that check
#   docker/test-frontend.sh lint [args]   ESLint, e.g. lint src/routes/auth
#   docker/test-frontend.sh test [args]   node --test, e.g. test scripts/proxy-auth.test.js
#   docker/test-frontend.sh build         type check and production build; the result is thrown away
#   docker/test-frontend.sh licenses      as in .github/workflows/license-check.yml
#
# The container engine is taken from CONTAINER_ENGINE (podman or docker). Without it, the
# script uses podman if installed, otherwise docker.
set -eu

cd "$(dirname "$0")/.."

ENGINE="${CONTAINER_ENGINE:-}"
if [ -z "$ENGINE" ]; then
    for candidate in podman docker; do
        if command -v "$candidate" >/dev/null 2>&1; then
            ENGINE="$candidate"
            break
        fi
    done
fi
case "$ENGINE" in
    podman|docker) ;;
    "") echo "No container engine found. Install podman or docker, or set CONTAINER_ENGINE." >&2; exit 1 ;;
    *) echo "Unsupported container engine: $ENGINE (use podman or docker)." >&2; exit 1 ;;
esac

IMAGE="openinvento-frontend-test"

# Only the files that the image needs, because the folder may hold the node_modules of the host.
tar -cf - -C frontend package.json pnpm-lock.yaml pnpm-workspace.yaml -C ../docker frontend-test.Containerfile \
    | "$ENGINE" build --quiet --file frontend-test.Containerfile --tag "$IMAGE" - >/dev/null

# The checks write next to the source, so they get a copy. The mounted folder stays as it is, and node_modules
# comes from the image, not from the host.
run() {
    "$ENGINE" run --rm --volume "$PWD/frontend:/source:ro" "$IMAGE" sh -c '
        tar -C /source --exclude=./node_modules --exclude=./dist --exclude="*.tsbuildinfo" -cf - . | tar -C /app -xf -
        exec "$@"' sh "$@"
}

mode="${1:-all}"
[ "$#" -gt 0 ] && shift

case "$mode" in
    translations) run sh -c 'pnpm run i18n:check && pnpm run i18n:test' ;;
    lint)
        [ "$#" -eq 0 ] && set -- .
        run pnpm exec eslint --max-warnings=0 "$@"
        ;;
    test)
        [ "$#" -eq 0 ] && set -- "scripts/*.test.js"
        run node --test "$@"
        ;;
    build) run pnpm run build ;;
    licenses) run pnpm run license:check ;;
    all) run sh -c 'pnpm run i18n:check && pnpm run lint && node --test "scripts/*.test.js" && pnpm run build' ;;
    *)
        echo "Unknown mode: $mode (use translations, lint, test, build, licenses or all)" >&2
        exit 2
        ;;
esac
