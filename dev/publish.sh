#!/bin/sh
set -eu
out=$1
for project in server test-client; do
    dotnet restore "$project" --locked-mode
    dotnet publish "$project" --no-restore -c Release -p:UseAppHost=false -o "$out/$project"
done
mkdir -p "$out/config" "$out/saves"
cp server/data/config.json "$out/config/"
cp dev/entrypoint.sh "$out/"
