#!/bin/bash
# GRIT Film Studio: sign the Mac app with the Developer ID certificate, have Apple notarize it, and staple the ticket,
# so it opens on any Mac with only the usual "downloaded from the internet" question (no "Open Anyway").
# Run by .github/workflows/build.yml. Without the Apple secrets the app keeps its ad-hoc signature (it still runs,
# but macOS asks users to allow it in Privacy & Security), and the build says so.
#
#   packaging/sign_mac.sh "dist/GRIT Film Studio.app"
#
# Secrets (GitHub › Settings › Secrets and variables › Actions), set up as in packaging/MAC_SIGNING.md:
#   APPLE_CERT_P12_BASE64  the "Developer ID Application" certificate and its private key, exported as .p12, base64
#   APPLE_CERT_PASSWORD    the password chosen when exporting the .p12
#   APPLE_API_KEY_P8       the App Store Connect API key file (AuthKey_XXXXXXXXXX.p8), its whole text
#   APPLE_API_KEY_ID       that key's Key ID
#   APPLE_API_ISSUER_ID    the Issuer ID shown above the keys
set -euo pipefail
APP="$1"
EXE="$APP/Contents/MacOS/$(/usr/libexec/PlistBuddy -c 'Print CFBundleExecutable' "$APP/Contents/Info.plist")"

if [ -z "${APPLE_CERT_P12_BASE64:-}" ]; then
  echo "::warning::No Developer ID certificate (APPLE_CERT_P12_BASE64): the Mac app is only ad-hoc signed, so macOS will ask users to allow it."
  codesign --force --deep --sign - "$APP"
  codesign --verify --deep --strict "$APP"
  exit 0
fi
for v in APPLE_CERT_PASSWORD APPLE_API_KEY_P8 APPLE_API_KEY_ID APPLE_API_ISSUER_ID; do
  [ -n "${!v:-}" ] || { echo "::error::$v is not set (see packaging/MAC_SIGNING.md)"; exit 1; }
done

WORK="$(mktemp -d)"
KC="$WORK/signing.keychain-db"
KCPW="$(uuidgen)"
cleanup() { security delete-keychain "$KC" >/dev/null 2>&1 || true; rm -rf "$WORK"; }
trap cleanup EXIT

# 1. a throwaway keychain holding only the certificate, for this build
echo "$APPLE_CERT_P12_BASE64" | base64 --decode > "$WORK/cert.p12"
security create-keychain -p "$KCPW" "$KC"
security set-keychain-settings -lut 21600 "$KC"
security unlock-keychain -p "$KCPW" "$KC"
security import "$WORK/cert.p12" -k "$KC" -P "$APPLE_CERT_PASSWORD" -T /usr/bin/codesign
# Apple's "Developer ID Certification Authority" (G2) intermediate: without it the certificate has no chain to Apple's
# root, and find-identity reports 0 valid identities. The .p12 holds only our certificate, so fetch it from Apple.
curl -fsSL --retry 3 -o "$WORK/DeveloperIDG2CA.cer" https://www.apple.com/certificateauthority/DeveloperIDG2CA.cer
openssl x509 -inform DER -in "$WORK/DeveloperIDG2CA.cer" -noout -subject | grep -q 'Developer ID Certification Authority' \
  || { echo "::error::Downloaded DeveloperIDG2CA.cer is not Apple's Developer ID intermediate"; exit 1; }
security import "$WORK/DeveloperIDG2CA.cer" -k "$KC" -t cert
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$KCPW" "$KC" >/dev/null
security list-keychains -d user -s "$KC" $(security list-keychains -d user | tr -d '"')
IDENTITY="$(security find-identity -v -p codesigning "$KC" | grep -o '"Developer ID Application: [^"]*"' | head -1 | tr -d '"')"
[ -n "$IDENTITY" ] || { echo "::error::The .p12 has no 'Developer ID Application' certificate"; security find-identity -v "$KC"; exit 1; }
echo "Signing as: $IDENTITY"

# 2. sign: the program inside first, then the app (hardened runtime and a secure timestamp, as notarization requires)
codesign --force --options runtime --timestamp --sign "$IDENTITY" "$EXE"
codesign --force --options runtime --timestamp --sign "$IDENTITY" "$APP"
codesign --verify --deep --strict --verbose=2 "$APP"

# 3. notarize: Apple scans the app (usually a few minutes) and issues a ticket
printf '%s\n' "$APPLE_API_KEY_P8" > "$WORK/key.p8"
ditto -c -k --keepParent "$APP" "$WORK/notarize.zip"
xcrun notarytool submit "$WORK/notarize.zip" --key "$WORK/key.p8" --key-id "$APPLE_API_KEY_ID" --issuer "$APPLE_API_ISSUER_ID" \
  --wait --timeout 45m --output-format json | tee "$WORK/notary.json"
STATUS="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("status",""))' "$WORK/notary.json")"
if [ "$STATUS" != "Accepted" ]; then
  ID="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("id",""))' "$WORK/notary.json")"
  echo "::error::Apple didn't notarize the app (status: $STATUS). Apple's report:"
  [ -n "$ID" ] && xcrun notarytool log "$ID" --key "$WORK/key.p8" --key-id "$APPLE_API_KEY_ID" --issuer "$APPLE_API_ISSUER_ID" || true
  exit 1
fi

# 4. staple the ticket into the app, so it opens cleanly even offline, and check it the way a user's Mac will
xcrun stapler staple "$APP"
xcrun stapler validate "$APP"
spctl --assess --type execute --verbose=4 "$APP" 2>&1 | tee "$WORK/spctl.txt"
grep -q "Notarized Developer ID" "$WORK/spctl.txt" || { echo "::error::Gatekeeper doesn't see a notarized Developer ID app"; exit 1; }
echo "Signed, notarized and stapled: $APP"
