#!/bin/sh
set -eu
umask 077
mkdir -p data saves
# Refresh image data, preserving the writable config volume across recreations.
cp -R /home/app/server/data/. data/
ln -sf /home/app/config/config.json data/config.json
exec dotnet /home/app/server/DurangoServer.dll --radiotower
