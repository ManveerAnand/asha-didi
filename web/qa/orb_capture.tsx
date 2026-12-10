// Mounts the app's real orb, large, for brand/render_icons.py to read its canvas. The script owns the clock.
import { createRoot } from "react-dom/client";
import { LivingOrb, type OrbState } from "../src/orb";

const state = (new URLSearchParams(location.search).get("state") ?? "idle") as OrbState;
// 1638 CSS px at device scale 1.25 (the orb's cap) is a canvas of about 2048 px.
createRoot(document.body.appendChild(document.createElement("div"))).render(<LivingOrb state={state} size={1638} />);
