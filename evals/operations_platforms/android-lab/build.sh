#!/usr/bin/env bash
# Build a disposable, offline evaluation APK without Gradle, downloads or installation.
set -eu
umask 077
root="$(cd "$(dirname "$0")" && pwd)"
: "${JAVA_HOME:?Set JAVA_HOME to JDK 17}"
: "${ANDROID_HOME:?Set ANDROID_HOME to the Android SDK}"
out="$(mktemp -d "${TMPDIR:-/tmp}/operations-lesson.XXXXXXXX")"
tools="$ANDROID_HOME/build-tools/${1:-36.1.0}"
platform="$ANDROID_HOME/platforms/${2:-android-36}/android.jar"
export PATH="$JAVA_HOME/bin:$PATH"
mkdir "$out/classes" "$out/dex"
cd "$out"
"$tools/aapt2" link -I "$platform" --manifest "$root/AndroidManifest.xml" -o unsigned.apk
javac --release 11 -encoding UTF-8 -classpath "$platform" -d classes "$root"/*.java
jar cf lesson.jar -C classes .
"$tools/d8" --min-api 30 --lib "$platform" --output dex lesson.jar
(cd dex && zip -q ../unsigned.apk classes.dex)
"$tools/zipalign" -f 4 unsigned.apk aligned.apk
keytool -genkeypair -alias lab -keyalg RSA -keysize 2048 -validity 30 -dname 'CN=Offline Lesson Lab' \
  -keystore lab.p12 -storetype PKCS12 -storepass android -keypass android
"$tools/apksigner" sign --ks lab.p12 --ks-pass pass:android --out lesson.apk aligned.apk
"$tools/apksigner" verify --verbose lesson.apk
shasum -a 256 "$out/lesson.apk"
