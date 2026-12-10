#!/bin/sh
# Rebuild AndroidManifest-example.bin from AndroidManifest.xml with Android's own
# tool, so the reader in app/app_releases/apk_manifest.py is checked against real
# aapt2 output rather than against an encoder written next to it.
#
#   ANDROID_HOME=~/Library/Android/sdk sh tests/fixtures/apk/build.sh
#
# Needs build-tools (aapt2) and one platform (android.jar). Prints `aapt2 dump
# badging`, whose values test_app_releases.py expects.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
sdk=${ANDROID_HOME:?set ANDROID_HOME to the Android SDK}
aapt2=$(ls -d "$sdk"/build-tools/*/aapt2 | sort -V | tail -n 1)
jar=$(ls -d "$sdk"/platforms/android-*/android.jar | sort -V | tail -n 1)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
"$aapt2" link --manifest "$here/AndroidManifest.xml" -I "$jar" -o "$tmp/out.apk"
unzip -p "$tmp/out.apk" AndroidManifest.xml > "$here/AndroidManifest-example.bin"
"$aapt2" dump badging "$tmp/out.apk" | head -n 3
