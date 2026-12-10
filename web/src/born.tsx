// proto-C's chip and thread language, shared by the live cards, the intro and the face screen.
import { useEffect, useRef } from "react";
import "./born.css";

/** A thin glowing line from the orb to every chip. It stops at the chip's near edge, so it never runs over words:
 * into the side of a column beside the orb (PC), or down the middle channel and then across (phone). */
export function Threads({ orb, chips }: { orb: string; chips: string }) {
  const layer = useRef<SVGSVGElement>(null);
  useEffect(() => {
    let frame = 0;
    const draw = () => {
      const svg = layer.current;
      if (!svg) return; // a frame can land between unmount and cleanup
      const from = document.querySelector(orb)?.getBoundingClientRect();
      const targets = from?.width ? document.querySelectorAll(chips) : [];
      while (svg.children.length < targets.length) svg.append(document.createElementNS(svg.namespaceURI, "path"));
      // Positions are relative to the layer, so a transformed ancestor does not shift the lines.
      const base = svg.getBoundingClientRect();
      [...svg.children].forEach((thread, i) => {
        const target = targets[i];
        if (!target || !from) return thread.setAttribute("d", "");
        const to = target.getBoundingClientRect();
        const x = from.x + from.width / 2 - base.x, y = from.y + from.height / 2 - base.y;
        const left = to.x - base.x, right = to.right - base.x, cy = to.y + to.height / 2 - base.y;
        const beside = left - x > from.width / 2;
        thread.setAttribute("d", beside
          ? `M${x},${y} C${(x + left) / 2},${y} ${(x + left) / 2},${cy} ${left},${cy}`
          : `M${x},${y} C${x},${cy} ${x},${cy} ${(left + right) / 2 < x ? right : left},${cy}`);
        (thread as SVGPathElement).style.opacity = getComputedStyle(target).opacity;
      });
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [orb, chips]);
  return <svg ref={layer} className="threads" width="1" height="1" aria-hidden="true" />;
}

/** Ref for a `.born` element on the face screen: where the orb is from here, so CSS can fly it out and back. */
export function bornFromOrb(node: HTMLElement | null) {
  const orb = document.querySelector(".face-orb");
  const from = orb?.getBoundingClientRect();
  if (!node || !from) return;
  const at = node.getBoundingClientRect(); // its centre is the same at any scale
  // on a PC the orb is only now gliding aside: aim at where it is going
  const moving = getComputedStyle(orb!);
  const dx = parseFloat(moving.getPropertyValue("--orb-dx")) || 0, dy = parseFloat(moving.getPropertyValue("--orb-dy")) || 0;
  node.style.setProperty("--bx", `${from.x + from.width / 2 + dx - at.x - at.width / 2}px`);
  node.style.setProperty("--by", `${from.y + from.height / 2 + dy - at.y - at.height / 2}px`);
}
