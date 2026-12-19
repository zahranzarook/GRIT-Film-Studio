# Signing and notarizing the Mac app

Goal: people download GRIT Film Studio from the website, and macOS opens it with only the usual
"downloaded from the internet, open it?" question, never the "Apple could not verify…" block or **Open Anyway**.

Apple calls this a **Developer ID** signature plus **notarization**. Once the five secrets below are in GitHub,
every build signs the app, sends it to Apple to be checked (a few minutes, automatic) and attaches Apple's
approval to it (`packaging/sign_mac.sh`). Without them, builds work as before (ad-hoc signed).

Everything below is done once. It takes about 20 minutes on the Mac, after the Apple account is approved.

## 1. Apple Developer Program

Enroll at <https://developer.apple.com/programs/enroll/> ($99 a year).

- **Individual** (for now): approved in a day or two. The signature shows your name.
- **Organization** (later): needs the company's D-U-N-S number. An individual membership can be converted:
  contact Apple Developer Support with the D-U-N-S number. The Team ID stays the same. Afterwards, do steps 2 and 4
  again (a new certificate that shows GRIT Technologies) and replace the two certificate secrets. Nothing changes
  for people who already have the app.

## 2. The Developer ID certificate (on your Mac)

1. Open **Keychain Access** (Cmd+Space, "Keychain Access").
2. Menu **Keychain Access › Certificate Assistant › Request a Certificate From a Certificate Authority…**
   - User Email Address: your Apple ID email. Common Name: your name. CA Email: leave empty.
   - Choose **Saved to disk**, click Continue, and save the `.certSigningRequest` file.
3. Go to <https://developer.apple.com/account/resources/certificates/add>.
   - Choose **Developer ID Application** (not "Developer ID Installer", not "Apple Distribution"). Continue.
   - Profile type: **G2 Sub-CA**. Upload the `.certSigningRequest` file. Continue, then **Download**.
4. Double-click the downloaded `.cer` file. It goes into Keychain Access.
5. In Keychain Access, click **login** (left), then **My Certificates** (top). Find
   **Developer ID Application: Your Name (TEAMID)**, with a triangle you can open to show its private key.
6. Right-click it › **Export…** › format **Personal Information Exchange (.p12)** › save as `grit-developer-id.p12`.
   Choose a strong password when asked, and keep it (it's secret 2 below).

Keep the `.p12` file and its password private, like a password: anyone with both can sign apps as you.

## 3. The App Store Connect API key (for notarization)

1. Go to <https://appstoreconnect.apple.com/access/integrations/api>.
   If it asks, click **Request Access** first and accept the terms (once).
2. Under **Team Keys**, click **+** (Generate API Key). Name: `GRIT notarization`. Access: **Developer**. Generate.
3. Note the **Issuer ID** (shown above the list of keys) and the new key's **Key ID**.
4. Click **Download** next to the key. You get `AuthKey_XXXXXXXXXX.p8`. Apple lets you download it only once,
   so keep it safe.

## 4. Put the five secrets in GitHub

Repository **GRIT-Film-Studio** › **Settings** › **Secrets and variables** › **Actions** › **New repository secret**.
Add each one with exactly this name:

| Name | Value |
|---|---|
| `APPLE_CERT_P12_BASE64` | In Terminal, run `base64 -i ~/Downloads/grit-developer-id.p12 \| pbcopy` (use the path where you saved it), then paste. |
| `APPLE_CERT_PASSWORD` | The password you chose when exporting the `.p12`. |
| `APPLE_API_KEY_P8` | Open `AuthKey_XXXXXXXXXX.p8` in TextEdit and paste all of it, including the `-----BEGIN PRIVATE KEY-----` and `-----END PRIVATE KEY-----` lines. |
| `APPLE_API_KEY_ID` | The Key ID (10 characters). |
| `APPLE_API_ISSUER_ID` | The Issuer ID (looks like `xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`). |

Never paste these anywhere else (chat, email, the repository). GitHub keeps secrets encrypted and hides them
from build logs.

## 5. Check it

Run **Actions › Build Mac and Windows apps › Run workflow** (no release). In the mac job, the build step ends with
`Signed, notarized and stapled` and Gatekeeper's answer `source=Notarized Developer ID`. Then publish as usual.

To check a downloaded copy on any Mac:

```
spctl --assess --type execute --verbose=4 "/Applications/GRIT Film Studio.app"
```

It should say `accepted` and `source=Notarized Developer ID`.

## Yearly

The Developer ID certificate is valid for 5 years and the membership renews yearly. Apps signed while the
membership was active keep opening after it ends, but new builds can't be notarized until it's renewed.
