# Step-by-Step Guide: Connecting Automatic 0-Token YouTube Uploads (OAuth 2.0)

Once you complete this **one-time 5-minute setup**, you can upload both your **`16:9` Full Documentaries** (with custom `1280×720` thumbnail, chapters, AI disclosure flag, and `.srt` subtitles) and your **`9:16` Companion Shorts** directly to your YouTube channel as **`PRIVATE`** in **1 click inside Mission Control (`http://127.0.0.1:8765`)**—using **$0.00 and 0 Antigravity chat tokens**.

---

## Step 1: Verify Your Phone Number in YouTube Studio (1 Minute)
*(YouTube requires a 1-time SMS code before any channel—manual or API—can attach custom `1280×720` thumbnails or upload videos longer than 15 minutes. Works seamlessly with any Thai `+66` number.)*
1. Open [YouTube Studio](https://studio.youtube.com) in your browser.
2. Click **Settings** (bottom-left gear icon) -> **Channel** -> **Feature eligibility**.
3. Next to **2. Intermediate features**, click **Verify phone number**, enter your `+66` mobile number, and type the 6-digit SMS code.

---

## Step 2: Create a Free Google Cloud Project & Enable the YouTube API
1. Go to [https://console.cloud.google.com/](https://console.cloud.google.com/) and sign in with the Google account that owns your YouTube channel *(no credit card or billing account is needed for the YouTube Data API v3!)*.
2. Click the **Project dropdown** at the top-left (next to the Google Cloud logo) -> click **New Project**.
3. Name it **`Documentary Studio Uploader`** -> click **Create**, and make sure that new project is selected at the top-left.
4. In the top search bar, type **`YouTube Data API v3`**, click the result, and click the blue **Enable** button.

---

## Step 3: Configure the OAuth Consent Screen (And Avoid the 7-Day Expiry Trap!)
1. In the left sidebar, open **Google Auth Platform** (or **APIs & Services -> OAuth consent screen**).
2. Click **Get Started** (or choose **External** user type):
   - **App name:** `Documentary Studio Uploader`
   - **User support email:** Select your Gmail address
   - **Audience / User Type:** **External**
   - **Developer contact email:** Type your Gmail address -> click **Save / Create**.
3. **Add Data Access Scopes (Optional if prompted):** Under **Data Access -> Add or remove scopes**, check:
   - `.../auth/youtube.upload`
   - `.../auth/youtube.force-ssl` *(allows attaching custom thumbnails and `.srt` subtitle files)* -> click **Save**.
4. **Pro Tip — Stop the Token from Expiring Every 7 Days:**
   - Under **Audience** (or **OAuth consent screen**), Google starts new apps in **"Testing"** status (where tokens expire every 7 days).
   - First, under **Test users**, click **+ Add users** and add your Gmail address.
   - Or click **Publish App -> Confirm** to move status to **"In production"**. Even without submitting for public Google verification (since you are the *only* person signing into your own desktop script!), clicking *Advanced -> Go to Documentary Studio Uploader (unsafe)* once during your own login gives you a **permanent refresh token that doesn't expire every 7 days**.

---

## Step 4: Download `client_secrets.json` into `credentials/`
1. In the left sidebar, go to **APIs & Services -> Credentials** (or **Google Auth Platform -> Clients**).
2. Click **+ Create Credentials** -> **OAuth client ID** (or **+ Create Client**).
3. For **Application type**, choose **Desktop app** (critical: do *not* pick Web application!).
4. Name it `Local Studio Desktop` -> click **Create**.
5. In the popup, click **Download JSON**.
6. Rename that downloaded `.json` file to exactly:
   **`client_secrets.json`**
7. Move it into your workspace's `credentials` folder:
   `c:\Users\USER\Documents\AI slop vid maker\credentials\client_secrets.json`

---

## Step 5: Authorize Once (`0` Chat Tokens!)
1. Either double-click **`Connect_YouTube_Once.bat`** in your project folder **OR** click **`Connect YouTube Account`** inside Mission Control (`http://127.0.0.1:8765`).
2. Your web browser will open Google Sign-In:
   - Pick your Google account (and select your YouTube Brand Channel if prompted!).
   - If Google shows *"Google hasn't verified this app"* (normal because it's your personal desktop app!), click **Advanced** -> **Go to Documentary Studio Uploader (unsafe)** -> check the boxes -> click **Continue**.
3. The window will say *"The authentication flow has completed"* and automatically save `credentials\youtube_token.json` on your PC.

---

## Step 6: Uploading Any Video Pair in 1 Click (And Know the Free Daily Quota!)
- Inside **Mission Control (`http://127.0.0.1:8765`)**, select your `16:9` Full Video -> click **`Upload to YouTube as PRIVATE`**, then switch to the **`9:16` Short** tab -> click **`Upload to YouTube as PRIVATE`**.
- Both upload straight from your PC to YouTube Studio (0 Antigravity tokens used!), complete with title, auto-chapters, archival credits, thumbnail, and synthetic-media disclosure checked automatically.
- Then open **YouTube Studio -> Content**, link the `16:9` video inside the Short's **"Related Video"** box, preview both, and switch visibility from **Private** to **Public**!
- *(Note on Google's Free Daily API Quota: Google gives every free Cloud project `10,000 quota units/day`, and each `videos.insert` upload costs `1,600 units`—meaning you can auto-upload up to **5–6 videos per day** for `$0.00`, which easily covers 2–3 full `16:9 + 9:16` episode pairs every single day!)*
