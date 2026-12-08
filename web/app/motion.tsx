"use client";

import { useRef, type ReactNode, type RefObject } from "react";
import gsap from "gsap";
import { useGSAP } from "@gsap/react";

gsap.registerPlugin(useGSAP);

const calm = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Rise in on mount, staggered by position among siblings. Polling re-renders do not replay it. */
export function useRise(ref: RefObject<HTMLElement | null>) {
  useGSAP(() => {
    const element = ref.current;
    if (!element || calm()) return;
    const order = Array.from(element.parentElement?.children ?? []).indexOf(element);
    gsap.from(element, { y: 18, autoAlpha: 0, duration: .7, ease: "power3.out", delay: Math.min(order, 6) * .07, clearProps: "transform,opacity,visibility" });
  }, { scope: ref });
}

export function Rise({ className, children, as: Tag = "div" }: { className?: string; children: ReactNode; as?: "div" | "section" }) {
  const ref = useRef<HTMLDivElement>(null);
  useRise(ref);
  return <Tag className={className} ref={ref}>{children}</Tag>;
}

/** Tween a number to its new value whenever it changes. */
export function CountUp({ value, format }: { value: number; format: (value: number) => string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const shown = useRef(0);
  useGSAP(() => {
    const state = { n: shown.current };
    const paint = () => { shown.current = state.n; if (ref.current) ref.current.textContent = format(Math.round(state.n)); };
    if (calm()) { state.n = value; paint(); return; }
    paint();
    gsap.to(state, { n: value, duration: 1.2, ease: "power2.out", onUpdate: paint });
  }, { dependencies: [value] });
  return <span ref={ref}>{format(value)}</span>;
}

/** Run an entrance timeline inside a container each time `key` changes (new rows, new chart data). */
export function useEntrance(scope: RefObject<HTMLElement | null>, key: string, build: (select: gsap.utils.SelectorFunc) => void) {
  useGSAP(() => {
    if (scope.current && !calm()) build(gsap.utils.selector(scope));
  }, { scope, dependencies: [key] });
}

/** Slide the highlight of a segmented control to the active item. */
export function useThumb(scope: RefObject<HTMLElement | null>, key: string) {
  const placed = useRef(false);
  useGSAP(() => {
    const nav = scope.current, active = nav?.querySelector<HTMLElement>("[aria-current]"), thumb = nav?.querySelector<HTMLElement>(".thumb");
    if (!nav || !thumb) return;
    if (!active) { gsap.set(thumb, { autoAlpha: 0 }); return; }
    const to = { x: active.offsetLeft, width: active.offsetWidth, autoAlpha: 1 };
    if (placed.current && !calm()) gsap.to(thumb, { ...to, duration: .45, ease: "power3.out" });
    else gsap.set(thumb, to);
    placed.current = true;
  }, { scope, dependencies: [key] });
}

export { gsap, useGSAP };
