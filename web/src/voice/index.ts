// STUB by coordinator so the UI can build. AGENT C replaces the internals; keep these signatures.
export type VoiceMode = "sarvam" | "browser" | "none";

type SR = { lang: string; interimResults: boolean; continuous: boolean; start(): void; stop(): void; abort(): void;
  onresult: ((e: any) => void) | null; onerror: ((e: any) => void) | null; onend: (() => void) | null };
const SRClass: (new () => SR) | undefined = (globalThis as any).SpeechRecognition || (globalThis as any).webkitSpeechRecognition;
let current: SR | null = null;

export async function voiceStatus(): Promise<{ stt: VoiceMode; tts: VoiceMode }> {
  return { stt: SRClass ? "browser" : "none", tts: "speechSynthesis" in globalThis ? "browser" : "none" };
}

export function listenOnce(opts: { onPartial?: (text: string) => void; signal?: AbortSignal } = {}): Promise<string> {
  return new Promise((resolve, reject) => {
    if (!SRClass) return reject(new Error("unsupported"));
    const r = new SRClass();
    current = r;
    r.lang = "hi-IN"; r.interimResults = true; r.continuous = false;
    let finalText = "";
    r.onresult = (e: any) => {
      let all = "";
      for (let i = 0; i < e.results.length; i++) all += e.results[i][0].transcript;
      finalText = all;
      opts.onPartial?.(all);
    };
    r.onerror = (e: any) => reject(new Error(e.error === "not-allowed" ? "not-allowed" : e.error === "network" ? "network" : "no-speech"));
    r.onend = () => { current = null; finalText.trim() ? resolve(finalText.trim()) : reject(new Error("no-speech")); };
    opts.signal?.addEventListener("abort", () => r.abort());
    r.start();
  });
}

export function stopListening(): void { current?.stop(); }

export function speak(speech: string): Promise<void> {
  return new Promise((resolve) => {
    try {
      const u = new SpeechSynthesisUtterance(speech);
      u.lang = "hi-IN";
      u.onend = () => resolve(); u.onerror = () => resolve();
      speechSynthesis.cancel(); speechSynthesis.speak(u);
    } catch { resolve(); }
  });
}

export function cancelSpeech(): void { try { speechSynthesis.cancel(); } catch { /* no speech support */ } }
