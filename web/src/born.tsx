// proto-C's chip and thread language, shared by the live cards, the intro and the face screen.
import { useEffect, useRef } from "react";
import "./born.css";

/** A thin glowing line from the orb to every chip, following both while they move. */
export function Threads({ orb, chips }: { orb: string; chips: string }) {
  const layer = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let frame = 0;
    const draw = () => {
      const holder = layer.current;
      if (!holder) return; // a frame can land between unmount and cleanup
      const from = document.querySelector(orb)?.getBoundingClientRect();
      const targets = from?.width ? document.querySelectorAll(chips) : [];
      while (holder.children.length < targets.length) holder.append(document.createElement("b"));
      // Positions are relative to the layer, so a transformed ancestor does not shift the lines.
      const base = holder.getBoundingClientRect();
      [...holder.children].forEach((thread, i) => {
        const style = (thread as HTMLElement).style;
        const target = targets[i];
        if (!target || !from) { style.opacity = "0"; return; }
        const to = target.getBoundingClientRect();
        const x = from.x + from.width / 2, y = from.y + from.height / 2;
        const dx = to.x + to.width / 2 - x, dy = to.y + to.height / 2 - y;
        style.transform = `translate(${x - base.x}px,${y - base.y}px) rotate(${Math.atan2(dy, dx)}rad) scaleX(${Math.hypot(dx, dy) / 100})`;
        style.opacity = String(Math.min(0.85, Number(getComputedStyle(target).opacity)));
      });
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [orb, chips]);
  return <div ref={layer} className="threads" aria-hidden="true" />;
}

/** Ref for a `.born` element on the face screen: where the orb is from here, so CSS can fly it out and back. */
export function bornFromOrb(node: HTMLElement | null) {
  const from = document.querySelector(".face-orb")?.getBoundingClientRect();
  if (!node || !from) return;
  const at = node.getBoundingClientRect(); // its centre is the same at any scale
  node.style.setProperty("--bx", `${from.x + from.width / 2 - at.x - at.width / 2}px`);
  node.style.setProperty("--by", `${from.y + from.height / 2 - at.y - at.height / 2}px`);
}
