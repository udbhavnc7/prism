import { ShaderHeroBackdrop } from "./ui-kit/ShaderHeroBackdrop";
import { ConstellationAccent } from "./ui-kit/ThreeUIControls";

export default function HeroScene() {
  return (
    <div className="prism-art" aria-hidden="true">
      <ShaderHeroBackdrop />
      <ConstellationAccent />
      <div className="prism-floor" />
      <div className="optical-stack">
        {Array.from({ length: 7 }, (_, i) => (
          <i key={i} style={{ top: i * 9, zIndex: 7 - i }} />
        ))}
      </div>
    </div>
  );
}
