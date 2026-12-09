# ASHA Didi — Android App Guide (Beginner-Friendly)

ASHA Didi's Android app (`in.ashadidi.app`) wraps the existing `web/dist` React app using **Capacitor** and adds a custom Kotlin plugin (`OfflineSpeechPlugin`) for **on-device Hindi speech recognition** (`hi-IN`) that works in **Airplane Mode**.

The web app in a normal browser is completely untouched: all native plugin code runs only when `Capacitor.isNativePlatform()` is `true`.

---

## 1. One-Time Setup on Windows (Install Android Studio)

You only need free, open-source tools.

1. **Install Android Studio** (free from [developer.android.com/studio](https://developer.android.com/studio)):
   - Run the installer and accept the default **Standard** setup (this installs the Android SDK, platform tools including `adb`, and an Android emulator).
   - Open Android Studio once → **Settings → Languages & Frameworks → Android SDK** → verify **Android 15 (API 35)** is checked and installed.
2. **Add `ANDROID_HOME` and `adb` to your Windows PATH** (or run inside Android Studio's terminal):
   - Default SDK path on Windows: `C:\Users\<your-username>\AppData\Local\Android\Sdk`
   - In PowerShell (for the current session):
     ```powershell
     $env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
     $env:PATH = "$env:ANDROID_HOME\platform-tools;$env:PATH"
     adb --version
     ```
3. **JDK 21 check:** Capacitor 7's Android Gradle build compiles with Java 21. Android Studio bundles its own JBR 21 automatically when you build inside Android Studio. If building from PowerShell with `./gradlew`, point `JAVA_HOME` to a JDK 21 installation (for example `D:\` if `D:\bin\java.exe` is OpenJDK 21, or Android Studio's bundled `C:\Program Files\Android\Android Studio\jbr`).

---

## 2. Enable USB Debugging on Your Android Phone

1. On your Android phone, open **Settings → About phone**.
2. Tap **Build number** (or **MIUI / HyperOS version** on Xiaomi/Redmi) **7 times** until it says *"You are now a developer!"*.
3. Go back to **Settings → System → Developer options** (or **Additional settings → Developer options**).
4. Turn on **USB debugging** (on Xiaomi/Redmi, also turn on **Install via USB** and **USB debugging (Security settings)** if prompted).
5. Plug your phone into your laptop with a USB data cable and tap **Allow** on the *"Allow USB debugging?"* popup on your phone.
6. Verify your laptop sees the phone:
   ```powershell
   adb devices
   ```
   You should see your device serial followed by `device` (not `unauthorized`).

---

## 3. Configure the Backend API URL (Laptop Tunnel or USB)

Because the Android app loads its UI from the bundled `web/dist` files inside the APK (`https://localhost`), it needs to know where your FastAPI backend lives when online.

There are **three** ways to set or change it (in priority order):

### Option A — Change inside the Android app without rebuilding (fastest for rotating `trycloudflare.com` URLs)
1. Open the ASHA Didi Android app → tap **Settings (⚙️)** → **सर्वर का पता / Server address**.
2. Paste your current Cloudflare Quick Tunnel URL (e.g. `https://random-words.trycloudflare.com`) and tap **Save**.
3. Tap **Reset default** anytime to revert to the build-time URL.

### Option B — Bake the laptop tunnel URL into the build (`VITE_API_BASE_URL`)
Set `VITE_API_BASE_URL` before running `npm run cap:sync` (see `web/.env.android.example`):

```powershell
cd "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\web"
$env:VITE_API_BASE_URL = "https://your-laptop-tunnel.trycloudflare.com"
npm run cap:sync
```

> **Note:** Normal browser builds (`npm run build` served by FastAPI or Render) ignore `VITE_API_BASE_URL` and keep using relative `/api/*` paths.

### Option C — Talk directly to your laptop over USB (`adb reverse`, no tunnel needed!)
If `VITE_API_BASE_URL` is unset, the Android app defaults to `http://127.0.0.1:3700`. Forward port `3700` over USB:

```powershell
adb reverse tcp:3700 tcp:3700
```
Now the phone's `http://127.0.0.1:3700` reaches your laptop's local `uvicorn` server directly over the USB cable — zero Wi-Fi or Cloudflare tunnel needed while developing!

---

## 4. Build and Install the Offline APK

### Method 1 — Inside Android Studio (easiest for beginners)
1. Sync the built web bundle into the Android project:
   ```powershell
   cd "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\web"
   Remove-Item Env:CAPACITOR_SERVER_URL -ErrorAction SilentlyContinue
   npm run cap:sync
   npm run cap:open
   ```
2. Wait for Android Studio to finish its first Gradle sync (1–3 minutes the first time).
3. Select your plugged-in phone in the top toolbar and click the green **Run (▶)** button.

### Method 2 — From PowerShell (command-line APK build)
```powershell
cd "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\web"
Remove-Item Env:CAPACITOR_SERVER_URL -ErrorAction SilentlyContinue
npm run cap:sync

cd "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\web\android"
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
$env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"   # or your JDK 21 folder
.\gradlew.bat assembleDebug
```

The installable debug APK is created at:
```text
web/android/app/build/outputs/apk/debug/app-debug.apk
```

Install it directly over USB with:
```powershell
adb install -r "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\web\android\app\build\outputs\apk\debug\app-debug.apk"
```

---

## 5. One-Time Phone Setup for Airplane-Mode Hindi Voice

Google's on-device Hindi speech model (~40–60 MB) lives in Android's system speech service (0 MB added to the APK), but many phones do not pre-download Hindi out of the box.

1. With Wi-Fi/internet **ON** once, open **ASHA Didi** on the phone.
2. Tap **Settings (⚙️)** → **ऑफ़लाइन हिंदी आवाज़ पैक / Offline Hindi voice pack** → **Download offline Hindi pack**.
   - On Android 13+, this triggers Android's built-in `hi-IN` model download and opens the system language pack screen.
   - On Android 11–12, it opens Voice Input / Speech settings — choose **Google Voice Typing → Offline speech recognition → Hindi (India)** and tap Download.
3. Tap the mic button once and accept the **Microphone (`RECORD_AUDIO`)** permission (a clear Hindi explanation appears first; if you decline, ASHA Didi opens the tap checklist form without crashing).
4. **Verify offline:** Turn on **Airplane Mode** (Wi-Fi OFF, Mobile Data OFF), tap the mic, and say:
   > *"सुनीता देवी का बीपी 130 बटा 85 है, हीमोग्लोबिन 10.2 है, सातवां महीना है"*
   
   Live Hindi words should appear as you speak, the visit fields should fill in within ~1 second using the on-device TypeScript NLU, and Didi should read back using the bundled Bulbul clips.

---

## 6. Iterating Without Reinstalling the APK (Live Reload)

Think of the Android app as two layers:
- **Native Shell (APK):** Kotlin plugin, permissions, Capacitor bridge. Changes rarely.
- **Web Bundle (`web/src`):** React screens, CSS, Hindi copy, NLU rules. Changes constantly.

During development, you can see every React/CSS/NLU edit on your real phone **instantly without rebuilding the APK**.

### Option A — USB `adb reverse` Live Reload (Recommended on Windows)
No Wi-Fi IP changes, no Windows Firewall prompts, and `http://localhost:5173` is a secure context on Android WebView.

1. Forward Vite (`5173`) and FastAPI (`3700`) over USB:
   ```powershell
   adb reverse tcp:5173 tcp:5173
   adb reverse tcp:3700 tcp:3700
   ```
2. Point Capacitor at your dev server and copy config once (no APK reinstall needed after the first run):
   ```powershell
   cd "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\web"
   $env:CAPACITOR_SERVER_URL = "http://localhost:5173"
   npx cap copy android
   ```
3. Launch the app once from Android Studio (or `./gradlew.bat assembleDebug` + `adb install -r`).
4. Start Vite in `web/`:
   ```powershell
   npm run dev
   ```
   Every time you save a `.tsx`, `.ts`, or `.css` file, the phone refreshes automatically in under a second!

### Option B — Wireless Live Reload Over Wi-Fi
1. Connect laptop and phone to the same Wi-Fi network.
2. Find your laptop's local IPv4 address using `ipconfig` (for example `192.168.1.50`).
3. Start Vite bound to all interfaces:
   ```powershell
   cd "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\web"
   npx vite --host 0.0.0.0
   ```
4. In a second terminal, sync the live-reload URL once and launch on the phone:
   ```powershell
   cd "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\web"
   $env:CAPACITOR_SERVER_URL = "http://192.168.1.50:5173"
   npx cap copy android
   ```
   *(If Windows Firewall prompts for Node.js on Private networks, click Allow.)*

> **Important before sharing or testing Airplane Mode:** Always unset `CAPACITOR_SERVER_URL` and run `npm run cap:sync` before building an APK for offline use, otherwise the APK will try to load from your laptop instead of the bundled `web/dist` files!
> ```powershell
> Remove-Item Env:CAPACITOR_SERVER_URL -ErrorAction SilentlyContinue
> npm run cap:sync
> ```

---

## 7. Which Changes Need a New APK?

| What you changed | Needs a new APK? | What to do instead |
|---|---|---|
| React UI (`web/src/*.tsx`), CSS (`styles.css`, `tokens.css`), Hindi/Hinglish/English copy (`i18n.ts`), offline NLU (`web/src/nlu/*`) | **No** (during dev) / **Yes** for standalone offline APK unless OTA is added | During dev: Live Reload refreshes instantly. For standalone offline APK: run `npm run cap:sync` + rebuild APK (or add free self-hosted `@capgo/capacitor-updater` OTA after the finale). |
| Changing backend tunnel URL (`trycloudflare.com`) | **No** | Update it directly inside the app under **Settings → Server address**. |
| Switching engine mode (`Auto` / `Online` / `Local only`) | **No** | Switch directly inside the app under **Settings**. |
| Editing Kotlin native code (`OfflineSpeechPlugin.kt`, `MainActivity.java`) | **Yes** | Rebuild and reinstall the APK. |
| Editing `AndroidManifest.xml` permissions, app name/icon, `applicationId` (`in.ashadidi.app`), or `build.gradle` / Capacitor plugins | **Yes** | Run `npx cap sync android`, then rebuild and reinstall the APK. |

---

## 8. How to Share the APK for Free (₹0)

1. **Direct APK Sideload (Fastest — demo day, friends, judges — ₹0):**
   - Upload `web/android/app/build/outputs/apk/debug/app-debug.apk` (or a signed release APK from Android Studio **Build → Generate Signed App Bundle / APK**) to **GitHub Releases**, **Google Drive**, or share over **WhatsApp**.
   - On the receiver's phone: tap the `.apk` file → if prompted, enable *"Install unknown apps"* for Chrome/WhatsApp/Files once → tap **Install**.
2. **Firebase App Distribution (Best for 5–200 pilot ASHA workers / testers — ₹0):**
   - Free on Firebase's **Spark Plan** (up to 2 GB per build, 500 testers per project, 200 testers per group).
   - Create a free Firebase project → enable **App Distribution** → upload your `.apk` → add tester emails or create an invite link.
   - Testers install Firebase *App Tester* once and get 1-tap update notifications whenever you upload a new APK.
3. **Post-Finale Free Over-The-Air (OTA) Web Updates (₹0):**
   - After the finale, you can add [`@capgo/capacitor-updater`](https://github.com/Cap-go/capacitor-updater) in free **Self-Hosted Manual Mode** hosting a static `update.json` + `dist.zip` on GitHub Releases so React/NLU fixes push to installed phones without asking testers to reinstall an APK.
