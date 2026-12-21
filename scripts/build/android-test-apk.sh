#!/usr/bin/env bash
# Build a disposable, offline evaluation APK without Gradle, downloads or installation.
set -eu
umask 077
repo="$(cd "$(dirname "$0")/../.." && pwd)"
case "${1:-}" in
  lesson) root="$repo/evals/operations_platforms/android-lab" ;;
  share) root="$repo/apps/android-share" ;;
  composer) root="$repo/evals/operations_platforms/android-lab/composer" ;;
  *) echo 'Expected lesson, share or composer' >&2; exit 2 ;;
esac
name="$1"
shift
: "${JAVA_HOME:?Set JAVA_HOME to JDK 17}"
: "${ANDROID_HOME:?Set ANDROID_HOME to the Android SDK}"
out="$(mktemp -d "${TMPDIR:-/tmp}/operations-$name.XXXXXXXX")"
tools="$ANDROID_HOME/build-tools/${1:-36.1.0}"
platform="$ANDROID_HOME/platforms/${2:-android-36}/android.jar"
export PATH="$JAVA_HOME/bin:$PATH"
mkdir "$out/classes" "$out/dex"
cd "$out"
"$tools/aapt2" link -I "$platform" --manifest "$root/AndroidManifest.xml" -o unsigned.apk
javac --release 11 -encoding UTF-8 -classpath "$platform" -d classes "$root"/*.java
jar cf "$name.jar" -C classes .
"$tools/d8" --min-api 30 --lib "$platform" --output dex "$name.jar"
(cd dex && zip -q ../unsigned.apk classes.dex)
"$tools/zipalign" -f 4 unsigned.apk aligned.apk
keytool -genkeypair -alias lab -keyalg RSA -keysize 2048 -validity 30 -dname 'CN=Local Operations Test' \
  -keystore lab.p12 -storetype PKCS12 -storepass android -keypass android
"$tools/apksigner" sign --ks lab.p12 --ks-pass pass:android --out "$name.apk" aligned.apk
"$tools/apksigner" verify --verbose "$name.apk"
shasum -a 256 "$out/$name.apk"
