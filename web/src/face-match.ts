// On-device face matching: tiny face detector, tiny landmarks and a 128-number descriptor.
// Only descriptors are kept (this device and /api/faces). No image is ever stored or uploaded.
import type { Role } from "./face";
import { diag } from "./voice/debug.ts";

// Euclidean distance; qa/face_match_test.ts holds the evidence. On the phone the owner scores ~0.32 and a
// different person scored 0.493, so 0.5 was too loose; a match also needs MATCH_FRAMES agreeing frames.
export const MATCH_THRESHOLD = 0.45;
export const MATCH_FRAMES = 2;
export const ENROL_FRAMES = 5;
export const SCAN_TIMEOUT_MS = 6_000;
const SERVER_FACES_MS = 3_000;
const MODEL_TIMEOUT_MS = 20_000; // a stalled download or compile must still end at the role picker
const DB = "asha-didi-faces"; // also deleted by clearLocalData (offline.ts) and sw.js
const STORE = "faces";
const FORGOTTEN_KEY = "asha-didi:faces-forgotten";

const USER_KEY = "asha-didi:user";

export type KnownFace = { name: string; role: Role; descriptor: number[] };

export function faceDistance(a: ArrayLike<number>, b: ArrayLike<number>) {
  let sum = 0;
  for (let i = 0; i < a.length; i += 1) sum += (a[i] - b[i]) ** 2;
  return Math.sqrt(sum);
}

/** The nearest known face under the threshold, else null. */
export function matchFace(descriptor: ArrayLike<number>, faces: KnownFace[]): KnownFace | null {
  let best: KnownFace | null = null;
  let bestDistance = MATCH_THRESHOLD;
  for (const face of faces) {
    const distance = faceDistance(descriptor, face.descriptor);
    if (distance < bestDistance) [best, bestDistance] = [face, distance];
  }
  return best;
}

export const averageDescriptor = (samples: ArrayLike<number>[]) =>
  Array.from({ length: samples[0].length }, (_, i) => samples.reduce((sum, s) => sum + s[i], 0) / samples.length);

let models: Promise<typeof import("@vladmandic/face-api")> | undefined;

/** Loaded on first use, so only the scan screen pays for it. */
export function loadFaceModels() {
  return models ??= (async () => {
    const faceapi = await import("@vladmandic/face-api");
    const { tinyFaceDetector, faceLandmark68TinyNet, faceRecognitionNet } = faceapi.nets;
    await Promise.all([tinyFaceDetector, faceLandmark68TinyNet, faceRecognitionNet].map((net) => net.loadFromUri("/models/face")));
    return faceapi;
  })().catch((error) => { models = undefined; throw error; });
}

// inputSize 320: at 224 the detector can prefer a patch of clothing over the face.
const detector = (faceapi: Awaited<ReturnType<typeof loadFaceModels>>) => new faceapi.TinyFaceDetectorOptions({ inputSize: 320 });

let warmed: Promise<void> | undefined;

/** The first inference compiles the shaders (seconds on a slow GPU), so each net runs once on a blank frame. */
const warmFaceModels = () => warmed ??= (async () => {
  const faceapi = await loadFaceModels();
  const blank = Object.assign(document.createElement("canvas"), { width: 320, height: 320 });
  await faceapi.detectSingleFace(blank, detector(faceapi));
  await faceapi.nets.faceLandmark68TinyNet.detectLandmarks(blank);
  await faceapi.nets.faceRecognitionNet.computeFaceDescriptor(blank);
})().catch((error) => { warmed = undefined; throw error; });

async function readDescriptor(video: HTMLVideoElement) {
  const faceapi = await loadFaceModels();
  const found = await faceapi.detectSingleFace(video, detector(faceapi))
    .withFaceLandmarks(true).withFaceDescriptor();
  return found ? Array.from(found.descriptor) : null;
}

async function idb<T>(mode: IDBTransactionMode, run: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const open = indexedDB.open(DB, 1);
    open.onupgradeneeded = () => open.result.createObjectStore(STORE, { keyPath: ["name", "role"] });
    open.onerror = () => reject(open.error);
    open.onsuccess = () => resolve(open.result);
  });
  try {
    return await new Promise<T>((resolve, reject) => {
      const transaction = db.transaction(STORE, mode);
      const request = run(transaction.objectStore(STORE));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onabort = () => reject(transaction.error);
    });
  } finally {
    db.close();
  }
}

const server = async () => (await import("./api.ts")).api;

/** This device's faces plus the workspace's server copy (faces enrolled on other devices), unless deleted here. */
export async function knownFaces(): Promise<KnownFace[]> {
  const local = await idb<KnownFace[]>("readonly", (store) => store.getAll()).catch(() => []);
  let remote: KnownFace[] = [];
  try {
    if (!localStorage.getItem(FORGOTTEN_KEY)) {
      // An unreachable server must not stall the scan: after 3 s only this device's faces count.
      const late = new Promise<null>((resolve) => window.setTimeout(() => resolve(null), SERVER_FACES_MS));
      const answer = await Promise.race([server().then((api) => api.faces()), late]);
      if (answer) {
        remote = answer;
        // An enrolment made while the server was unreachable never got its copy: send it now, so the
        // supervisor's board knows this ASHA's name instead of "Nayi ASHA".
        const missing = local.filter((face) => !answer.some((known) => known.name === face.name && known.role === face.role));
        for (const face of missing) void server().then((api) => api.addFace(face)).catch(() => {});
      }
    }
  } catch { /* offline: local faces only */ }
  return [...local, ...remote];
}

// Descriptors of the last unrecognised face, held in memory until enrolFace or the next scan.
let unknown: number[][] = [];

/**
 * Watches the live video until a known face (returned), up to ENROL_FRAMES of an unknown one ("new"),
 * or the timeout with no face at all (null).
 */
export type ScanStage = "warming" | "looking" | "seen";

export async function scanFace(video: HTMLVideoElement, alive: () => boolean,
  onStage: (stage: ScanStage) => void = () => {}): Promise<KnownFace | "new" | null> {
  unknown = [];
  const faces = knownFaces();
  // The scan's 6 s mean "nobody is here", so they start only once the models can actually look.
  let ready = false;
  onStage("warming");
  const warming = warmFaceModels().then(() => { ready = true; });
  const limit = performance.now() + MODEL_TIMEOUT_MS;
  while (!ready && alive() && performance.now() < limit) {
    await Promise.race([warming, new Promise((resolve) => setTimeout(resolve, 100))]);
  }
  onStage("looking");
  const deadline = performance.now() + SCAN_TIMEOUT_MS;
  const inTime = <T>(work: Promise<T>) => Promise.race([work,
    new Promise<null>((resolve) => setTimeout(() => resolve(null), Math.max(0, deadline - performance.now())))]);
  const samples: number[][] = [];
  let nearest = Infinity;
  const hits = new Map<string, number>();
  while (alive() && samples.length < ENROL_FRAMES && performance.now() < deadline) {
    const descriptor = video.readyState < 2 ? null : await inTime(readDescriptor(video));
    if (descriptor) {
      onStage("seen");
      const known = await inTime(faces) ?? [];
      for (const face of known) nearest = Math.min(nearest, faceDistance(descriptor, face.descriptor));
      const match = matchFace(descriptor, known);
      if (match) {
        const key = `${match.role}:${match.name}`;
        hits.set(key, (hits.get(key) ?? 0) + 1);
        // One lucky frame is not enough: a look-alike can dip under the threshold once.
        if (hits.get(key)! >= MATCH_FRAMES) { diag("face:scan", { result: "match", nearest: +nearest.toFixed(3) }); return match; }
      }
      samples.push(descriptor);
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  diag("face:scan", { result: samples.length ? "new" : "none", frames: samples.length, nearest: +nearest.toFixed(3) });
  if (!samples.length || !alive()) return null;
  unknown = samples;
  return "new";
}

/** Remembers whose face is signed in, for the greeting and the Supervisor header. */
export function setSignedIn(user: Pick<KnownFace, "name" | "role"> | null) {
  try {
    if (user) localStorage.setItem(USER_KEY, JSON.stringify({ name: user.name, role: user.role }));
    else localStorage.removeItem(USER_KEY);
  } catch { /* storage unavailable */ }
}

/** The signed-in name for this role; null when the role was picked without a face. */
export function signedInName(role: Role): string | null {
  try {
    const user = JSON.parse(localStorage.getItem(USER_KEY) ?? "null");
    return user?.role === role ? user.name : null;
  } catch {
    return null;
  }
}

/** True on a device that has never signed anyone in: no remembered user and no stored face (faces enrolled elsewhere do not count). */
export async function isNewDevice(): Promise<boolean> {
  try { if (localStorage.getItem(USER_KEY)) return false; } catch { /* storage unavailable */ }
  return !(await idb<KnownFace[]>("readonly", (store) => store.getAll()).catch(() => [])).length;
}

/** Renames the signed-in user here and on the server, so the supervisor's board shows the new name too. */
export async function renameSignedIn(name: string): Promise<boolean> {
  let user: { name: string; role: Role } | null = null;
  try { user = JSON.parse(localStorage.getItem(USER_KEY) ?? "null"); } catch { /* storage unavailable */ }
  const clean = name.trim().slice(0, 60);
  if (!user || !clean) return false;
  if (clean === user.name) return true;
  const old = user.name;
  setSignedIn({ name: clean, role: user.role });
  const face = await idb<KnownFace | undefined>("readonly", (store) => store.get([old, user!.role])).catch(() => undefined);
  if (face) await idb("readwrite", (store) => { store.delete([old, user!.role]); return store.put({ ...face, name: clean }); }).catch(() => {});
  return server().then((api) => api.renameFace(user!.role, old, clean)).then(() => true, () => !!face);
}

/** Saves the face from the last "new" scan under this name and role. False if there is nothing to save. */
export async function enrolFace(name: string, role: Role): Promise<boolean> {
  if (!unknown.length || !name.trim()) return false;
  const face: KnownFace = { name: name.trim().slice(0, 60), role, descriptor: averageDescriptor(unknown) };
  unknown = [];
  setSignedIn(face);
  try { localStorage.removeItem(FORGOTTEN_KEY); } catch { /* storage unavailable */ }
  const upload = server().then((api) => api.addFace(face)).then(() => true, () => false);
  try {
    // One person, one identity here too (the server does the same): drop this person's older entries.
    const local = await idb<KnownFace[]>("readonly", (store) => store.getAll()).catch(() => []);
    for (const old of local) {
      if (faceDistance(old.descriptor, face.descriptor) < MATCH_THRESHOLD) await idb("readwrite", (store) => store.delete([old.name, old.role]));
    }
    await idb("readwrite", (store) => store.put(face));
    return true; // the server copy is best effort, so enrolment works offline
  } catch {
    return upload;
  }
}

/** Deletes every stored descriptor. Throws if the server copy could not be deleted. */
export async function forgetFaces() {
  unknown = [];
  setSignedIn(null);
  try { localStorage.setItem(FORGOTTEN_KEY, "1"); } catch { /* storage unavailable */ }
  await idb("readwrite", (store) => store.clear());
  await (await server()).forgetFaces();
}
