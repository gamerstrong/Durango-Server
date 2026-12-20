#!/bin/sh
# Low-disk alternative for Docker engines using vfs. Only the runtime stage runs in Docker.
set -eu
cd "$(dirname "$0")/.."
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
sh dev/publish.sh "$stage/out"
# Reuse the exact runtime instructions and pinned base. No source or SDK in this context.
sed -n '/^FROM mcr.microsoft.com\/dotnet\/runtime:/,$p' Dockerfile |
    sed 's|--from=build ||;s| /out/ | out/ |' > "$stage/Dockerfile"
docker build -t durango-local:dev "$stage"
