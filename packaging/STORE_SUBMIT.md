# Microsoft Store submissions from GitHub

Every release builds the Store package. It goes to Microsoft only when you ask: tick **Also send the Store package
to Microsoft** when you run the build. The build then sends it to Partner Center and submits it for certification by
itself (job `store_submit` in `.github/workflows/build.yml`, using Microsoft's own Store Developer CLI). Microsoft
still reviews each update, usually within a few hours to 3 days; when it passes, Store users get the update
automatically. Nobody has to open Partner Center for updates.

It needs a Microsoft Entra app that may submit for GRIT Technologies, and its three values as GitHub secrets.
Without them the release works as before: the package stays as the `GRIT-Film-Studio-microsoft-store` artifact
for a manual upload.

## One-time setup (about 10 minutes)

### 1. Link a Microsoft Entra tenant to Partner Center
1. Open https://partner.microsoft.com/dashboard and sign in with the GRIT Technologies account (seller ID 98040060).
2. Click the gear icon (top right) › **Account settings** › **Organization profile** › **Tenants**.
3. If a tenant is already listed, skip to step 2 below.
   If not: **Associate** › **Create new Microsoft Entra ID**, then fill in:
   - domain: e.g. `grittech` (it becomes grittech.onmicrosoft.com)
   - an admin name and password (keep them safe)
   - your contact details

### 2. Create the app that submits updates
1. Gear icon › **Account settings** › **User management** › **Microsoft Entra applications**.
2. **Create Microsoft Entra application** (or **Add Microsoft Entra application**), and fill in:
   - Name: `GRIT Store publisher`
   - Reply URL: `https://grittech.io`
   - App ID URI: `https://grittech.io/store-publisher`
3. Under roles, tick **Manager**, then **Save**.
4. Open the new app. Copy the **Tenant ID** and the **Client ID**.
5. Click **Add new key**. Copy the **Key** right away: it is shown only once. It expires after 1 or 2 years (set a reminder).

### 3. Put the three values in GitHub
1. Open https://github.com/zahranzarook/GRIT-Film-Studio › **Settings** › **Secrets and variables** › **Actions** ›
   **New repository secret**.
2. Add three secrets:
   - `STORE_TENANT_ID`: the Tenant ID
   - `STORE_CLIENT_ID`: the Client ID
   - `STORE_CLIENT_SECRET`: the Key

Never paste these into a chat or an email; they only go into GitHub secrets.

### 4. Check the keys (optional, changes nothing)
GitHub › **Actions** › **Build Mac and Windows apps** › **Run workflow**, tick only **Only check the Partner Center
keys**, then **Run**. A green run means the Store submissions will work when you ask for one.

## Sending an update to the Store
- **With a new release:** Run workflow, tick **Publish a GitHub release** and **Also send the Store package to
  Microsoft**.
- **A version you've already released and tested:** Run workflow on that version's commit, tick **Build and test
  only the Microsoft Store package** and **Also send the Store package to Microsoft**.

## What happens on a release
- **Mac and website Windows users:** they get the update inside the app right away.
- **Store users:** nothing, unless you ticked the Store box. Then the `store_submit` job uploads the tested Store package, replaces the old package in a new
  submission, and submits it. You can follow it in Partner Center › GRIT Film Studio.
- **If an update is still in certification**, the new package joins that submission.

## If it fails
- **Microsoft rejects a submission:** you get the report by email, the same as a manual upload.
- **The job says "unauthorized":** the key expired or the app lost its Manager role. Add a new key in Partner
  Center and update `STORE_CLIENT_SECRET`.
- **Manual fallback, always available:** download the `GRIT-Film-Studio-microsoft-store` artifact from the release
  run and upload it in Partner Center › Packages.
