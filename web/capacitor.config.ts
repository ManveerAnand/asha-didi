import type { CapacitorConfig } from "@capacitor/cli";

const liveReloadUrl = process.env.CAPACITOR_SERVER_URL?.trim();

const config: CapacitorConfig = {
  appId: "in.ashadidi.app",
  appName: "ASHA Didi",
  webDir: "dist",
  server: {
    androidScheme: "https",
    ...(liveReloadUrl ? { url: liveReloadUrl, cleartext: true } : {}),
  },
  android: {
    allowMixedContent: true,
  },
};

export default config;
