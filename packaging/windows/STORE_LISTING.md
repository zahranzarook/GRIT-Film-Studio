# GRIT Film Studio on the Microsoft Store

Paste these into Partner Center. The account is the approved Individual
account (publisher display name GRIT Technologies, seller ID 98040060).

## 1. Reserve the name, then copy the identity

1. In Partner Center, go to **Apps and games → New product → MSIX or PWA app**.
2. Reserve **GRIT Film Studio**.
3. Open **Product management → Product identity** and copy these three values:
   - **Package/Identity/Name** (looks like `12345GRITTechnologies.GRITFilmStudio`)
   - **Package/Identity/Publisher** (looks like `CN=XXXXXXXX-XXXX-...`)
   - **Package/Properties/PublisherDisplayName** (`GRIT Technologies`)
4. Store them in GitHub as Actions variables. Go to the repo's **Settings → Secrets and variables → Actions → Variables**:
   - `MSIX_NAME`
   - `MSIX_PUBLISHER`
   - `MSIX_PUBLISHER_NAME`
5. Run the **Build Mac and Windows apps** workflow with **only_store** ticked.
6. Upload `GRIT-Film-Studio-<version>.msix` from the run's **GRIT-Film-Studio-microsoft-store** artifact. Use the file **without** "test-signed" in its name; the Store signs it.

## 2. Pricing and availability

- **Price:** Free.
- **Markets:** All.
- **In-app purchase:** the app has one optional purchase: unlock all styles, $9.99, paid once.
  - It is paid on our own checkout (Ziina), not Microsoft's.
  - The App Developer Agreement allows this for non-game apps, and Microsoft takes no fee on it.
  - Declare **"This product includes in-app purchases"** in the age-rating questionnaire and the listing.

## 3. Properties

- **Category:** Photo & video. Subcategory: none.
- **Privacy policy URL:** https://grittech.io/privacy
- **Website:** https://grittech.io/products/grit-film-studio
- **Support contact:** hello@grittech.io
- **System requirements:**
  - Windows 10 version 2004 or later, 64-bit.
  - 8 GB RAM recommended.
  - Internet for first-run setup and AI sign-in.

## 4. Age rating (IARC questionnaire)

- No violence, no sexual content, no gambling.
- Users cannot talk to each other.
- No location sharing.
- Includes in-app purchases.
- Expected rating: **3+ / Everyone**.

## 5. Store listing (English)

**Product name:** GRIT Film Studio

**Short description (max 100 chars):**
Turn a few words into a finished, styled video with AI. Make unlimited videos for free.

**Description:**

GRIT Film Studio turns an idea into a finished short video. Type what you want, pick a style, and the studio writes the script, builds every scene, animates it and renders an MP4 you can post.

How it works
- Describe the video in a sentence or two.
- Pick one of 130+ styles.
- The studio writes, designs and renders the film on your PC.

Free, with no account
- Make unlimited videos for free.
- 10 styles are free for everyone.
- Unlock all 130+ styles once for $9.99. No subscription and no GRIT account.

Bring your own AI
- Sign in with the AI you already use: Claude, ChatGPT/Codex, or a free option (OpenCode) that needs no account.
- Your sign-ins stay on your PC.

Made for creators
- Vertical 9:16 for Reels, TikTok and Shorts, and 16:9 for YouTube.
- Your finished videos save to Videos › GRIT Film Studio.

First launch downloads the free video engine and the AI tool you choose. After that the studio renders on your machine.

**What's new in this version:**
First Microsoft Store release. The Store keeps the app up to date.

**Features (one per line, max 20):**
- Turn a prompt into a finished video
- 130+ video styles, 10 free
- Make unlimited videos for free
- Vertical 9:16 and horizontal 16:9
- Use Claude, ChatGPT/Codex or free OpenCode
- Renders on your own PC
- One-time unlock, no subscription
- No account needed

**Search terms (max 7):** video maker, AI video, motion graphics, reels maker, explainer video, text to video, shorts maker

**Screenshots:**
- 1920x1080 frames from the 16:9 walkthrough:
  - setup screen
  - prompt box
  - style grid
  - render progress
  - finished video
  - AI sign-in
  - usage tab
- At least 1 is required; up to 10.

**Store logos:** 1:1 300x300, from the app icon.

## 6. Certification notes (Notes for certification)

> GRIT Film Studio is a full-trust desktop app (runFullTrust). It runs a small local server on 127.0.0.1:8795 and shows its window in Microsoft Edge app mode.
>
> First run: press **Install** on the setup screen. This downloads, from their official sources:
> - the free video engine: Node.js and its npm packages, plus FFmpeg
> - the AI command-line tool the user picks
>
> These go into %USERPROFILE%\.grit-film-studio. They are tools and data used by the app, not updates to the app's own code. Setup takes 1 to 3 minutes.
>
> To test without any account, choose **OpenCode (free)** as the AI. It needs no sign-in. Then type a prompt such as "15 second promo for a coffee shop", pick a free style and start the video. Rendering takes a few minutes.
>
> Updates: the app's built-in updater is switched off in the Store version. The app's update section says the Microsoft Store keeps the app up to date.
>
> Optional purchase: "Unlock all styles" ($9.99, once) opens our own checkout in the browser (pay.grittech.io, Ziina). It is allowed for non-game apps under App Developer Agreement section 4. All core features work without paying: unlimited videos and 10 styles.
