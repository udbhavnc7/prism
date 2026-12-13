import { useEffect, useState } from "react";
import { RibbonFieldBackground } from "../vendor/threeui/RibbonFieldBackground";

export default function HeroScene() {
  const [animate, setAnimate] = useState(false);
  useEffect(() => {
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setAnimate(!preference.matches && !document.hidden);
    update();
    preference.addEventListener("change", update);
    document.addEventListener("visibilitychange", update);
    return () => {
      preference.removeEventListener("change", update);
      document.removeEventListener("visibilitychange", update);
    };
  }, []);

  return (
    <div className="prism-art" aria-hidden="true">
      {animate && <RibbonFieldBackground speed={0.35} pointerAmount={0} />}
      <div className="prism-floor" />
      <div className="optical-stack">
        {Array.from({ length: 7 }, (_, i) => <i key={i} style={{ top: i * 9, zIndex: 7 - i }} />)}
      </div>
    </div>
  );
}
