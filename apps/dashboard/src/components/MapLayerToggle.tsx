import type { MapLayers } from "./MapView";

interface Props {
  layers: MapLayers;
  onChange: (layers: MapLayers) => void;
}

/** PRD §9.1's `[Heat] [Flow] [Risk] [Camera]` toggle group. Risk/Heat are
 * mutually exclusive fill modes — a zone polygon has one fill colour, so
 * "how dangerous" and "how full" can't both paint it at once — while Flow
 * and Camera are independent overlays that combine with either. */
export function MapLayerToggle({ layers, onChange }: Props) {
  const fillButton = (mode: MapLayers["fillMode"], label: string) => (
    <button
      onClick={() => onChange({ ...layers, fillMode: mode })}
      aria-pressed={layers.fillMode === mode}
      className={`rounded px-2.5 py-1 text-[11px] font-medium transition ${
        layers.fillMode === mode ? "bg-white text-[#0b1016]" : "text-white/70 hover:bg-white/10"
      }`}
    >
      {label}
    </button>
  );

  const toggleButton = (key: "showFlow" | "showCamera", label: string) => (
    <button
      onClick={() => onChange({ ...layers, [key]: !layers[key] })}
      aria-pressed={layers[key]}
      className={`rounded px-2.5 py-1 text-[11px] font-medium transition ${
        layers[key] ? "bg-white text-[#0b1016]" : "text-white/70 hover:bg-white/10"
      }`}
    >
      {label}
    </button>
  );

  return (
    <div className="absolute bottom-3 left-3 flex items-center gap-0.5 rounded-lg bg-[#0e141bdd] p-1 backdrop-blur">
      {fillButton("heat", "Heat")}
      {toggleButton("showFlow", "Flow")}
      {fillButton("risk", "Risk")}
      {toggleButton("showCamera", "Camera")}
    </div>
  );
}
