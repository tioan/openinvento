# Test environment for the frontend: the same Node.js version as CI and the production image, and the pnpm version
# and dependencies from package.json and pnpm-lock.yaml.
# The source is mounted at run time (see docker/test-frontend.sh), so the image only needs a rebuild when the
# dependencies change.
FROM node:24-slim

ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0

WORKDIR /app

RUN corepack enable

# pnpm-workspace.yaml holds the overrides the frozen lockfile is checked against.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile --strict-peer-dependencies
