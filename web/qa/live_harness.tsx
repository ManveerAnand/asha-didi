// Test page for live-sync.ts, driven by live_qa.py: saves through the app's API client and records what arrives.
import { createRoot } from "react-dom/client";
import { api } from "../src/api";
import { useLiveChanges, type Change } from "../src/live-sync";

const seen: (Change & { received: number })[] = [];
Object.assign(window, { seen, api });

function Harness() {
  useLiveChanges((changes) => seen.push(...changes.map((change) => ({ ...change, received: Date.now() }))));
  // Stands in for dashboard rows so the highlight can be checked.
  return <ul>{Array.from({ length: 200 }, (_, id) => <li key={id} data-live={`claim-${id}`}>{id}</li>)}</ul>;
}

createRoot(document.body.appendChild(document.createElement("div"))).render(<Harness />);
