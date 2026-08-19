import { LngLatBounds, Map as MapLibreMap, setWorkerUrl } from "maplibre-gl";
import type { LngLatLike, MapGeoJSONFeature, MapLayerMouseEvent, StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useRef } from "react";
import { ParticleSystem } from "../lib/particles";
import { levelOf, LEVEL_COLOR } from "../lib/risk";
import type { TwinVenue, ZoneState } from "../types";
// MapLibre derives its worker script URL from import.meta.url of its own
// module (see maplibre-gl-dev.mjs's defaultWorkerUrl()); under Vite's dev
// transform that doesn't resolve to a real http(s) URL, so the worker never
// starts and the map silently never finishes loading (no error — sources
// just stay unprocessed forever). Resolving the worker asset explicitly via
// Vite's `?url` import fixes both dev and the production build.
// eslint-disable-next-line import/no-unresolved
import maplibreWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
setWorkerUrl(maplibreWorkerUrl);

interface Props {
  twin: TwinVenue;
  zones: Record<string, ZoneState>;
  onHoverZone: (zoneId: string | null) => void;
}

// Blank offline style — no external tile/glyph host. This is a fictional
// venue plotted in its own local frame; a real basemap would add nothing
// but a network dependency the demo shouldn't need.
const BLANK_STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: "bg", type: "background", paint: { "background-color": "#0b1016" } }],
};

/** Paint every zone polygon from its current risk level. Split out because
 * it has to run from two places: the live-state effect, and the map's own
 * `load` handler — see the comment at the call site there. */
function paintZones(map: MapLibreMap, twin: TwinVenue, zones: Record<string, ZoneState>) {
  for (const z of twin.zones) {
    const s = zones[z.id];
    map.setFeatureState(
      { source: "zones", id: zoneNumericId(z.id) },
      { color: LEVEL_COLOR[levelOf(s)], density: s?.density ?? 0 },
    );
  }
}

export function MapView({ twin, zones, onHoverZone }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const particlesRef = useRef<ParticleSystem | null>(null);
  const zonesRef = useRef(zones);
  zonesRef.current = zones;

  // Map + zone layers — created once per twin.
  useEffect(() => {
    if (!containerRef.current) return;

    const bounds = new LngLatBounds();
    for (const z of twin.zones) for (const [lon, lat] of z.polygon) bounds.extend([lon, lat]);

    const map = new MapLibreMap({
      container: containerRef.current,
      style: BLANK_STYLE,
      bounds,
      fitBoundsOptions: { padding: 40 },
      attributionControl: false,
      dragRotate: false,
      pitchWithRotate: false,
    });
    mapRef.current = map;
    if (import.meta.env.DEV) (window as unknown as { __csMap?: unknown }).__csMap = map;
    map.on("error", (e) => console.error("[maplibre]", e.error?.message ?? e));

    map.on("load", () => {
      const features = twin.zones.map((z) => ({
        type: "Feature" as const,
        id: zoneNumericId(z.id),
        properties: { zone_id: z.id, name: z.name },
        geometry: { type: "Polygon" as const, coordinates: [z.polygon] },
      }));

      map.addSource("zones", { type: "geojson", data: { type: "FeatureCollection", features } });
      for (const f of features) {
        map.setFeatureState({ source: "zones", id: f.id }, { color: LEVEL_COLOR.green, density: 0 });
      }
      // The stream primes a new client with current state the moment it
      // connects, which usually beats MapLibre finishing its style load — and
      // the effect below can only no-op until the style is ready. Painting
      // once here from whatever has already arrived is what stops the map
      // opening all-green next to an open RED alert when the simulator is
      // paused and no further tick is coming to correct it.
      paintZones(map, twin, zonesRef.current);

      map.addLayer({
        id: "zones-fill",
        type: "fill",
        source: "zones",
        paint: {
          "fill-color": ["coalesce", ["feature-state", "color"], LEVEL_COLOR.green],
          "fill-opacity": 0.55,
        },
      });
      map.addLayer({
        id: "zones-outline",
        type: "line",
        source: "zones",
        paint: { "line-color": "#e8edf2", "line-width": 1, "line-opacity": 0.35 },
      });
      map.addLayer({
        id: "zones-outline-hover",
        type: "line",
        source: "zones",
        paint: {
          "line-color": "#ffffff",
          "line-width": 2,
          "line-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 1, 0],
        },
      });

      let hoveredId: number | null = null;
      map.on("mousemove", "zones-fill", (e: MapLayerMouseEvent) => {
        const f: MapGeoJSONFeature | undefined = e.features?.[0];
        if (!f) return;
        if (hoveredId !== null) map.setFeatureState({ source: "zones", id: hoveredId }, { hover: false });
        hoveredId = f.id as number;
        map.setFeatureState({ source: "zones", id: hoveredId }, { hover: true });
        onHoverZone(f.properties?.zone_id ?? null);
        map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", "zones-fill", () => {
        if (hoveredId !== null) map.setFeatureState({ source: "zones", id: hoveredId }, { hover: false });
        hoveredId = null;
        onHoverZone(null);
        map.getCanvas().style.cursor = "";
      });
    });

    particlesRef.current = new ParticleSystem(twin.zones, twin.origin_lon, twin.origin_lat);

    return () => {
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [twin]);

  // Live zone-state -> feature-state color updates.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !map.isStyleLoaded() || !map.getSource("zones")) return;
    paintZones(map, twin, zones);
  }, [zones, twin]);

  // Particle animation loop, drawn on a canvas overlaid on the map.
  useEffect(() => {
    const map = mapRef.current;
    const canvas = canvasRef.current;
    if (!map || !canvas) return;
    // Rebind as definite (non-null) locals — TS's null narrowing above does
    // not carry into the nested function declarations below, since they
    // could technically outlive the closure's assumptions.
    const m: MapLibreMap = map;
    const c0: HTMLCanvasElement = canvas;
    const ctx = c0.getContext("2d")!;
    let raf = 0;
    let last = performance.now();

    function resize() {
      const { clientWidth, clientHeight } = containerRef.current!;
      c0.width = clientWidth * devicePixelRatio;
      c0.height = clientHeight * devicePixelRatio;
      c0.style.width = `${clientWidth}px`;
      c0.style.height = `${clientHeight}px`;
    }
    resize();
    window.addEventListener("resize", resize);

    function draw(now: number) {
      const dt = Math.min(0.25, (now - last) / 1000);
      last = now;
      particlesRef.current?.setVelocities(zonesRef.current);
      particlesRef.current?.step(dt);

      ctx.save();
      ctx.scale(devicePixelRatio, devicePixelRatio);
      ctx.clearRect(0, 0, c0.width, c0.height);
      ctx.fillStyle = "rgba(232, 237, 242, 0.75)";
      const positions = particlesRef.current?.positionsLonLat() ?? [];
      for (const lonLat of positions) {
        const p = m.project(lonLat as LngLatLike);
        ctx.beginPath();
        ctx.arc(p.x, p.y, 1.4, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
      raf = requestAnimationFrame(draw);
    }
    raf = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
    };
  }, [twin]);

  return (
    <div ref={containerRef} className="relative h-full w-full">
      <canvas ref={canvasRef} className="pointer-events-none absolute inset-0" />
    </div>
  );
}

// MapLibre feature-state ids must be numbers; zone ids are "Z01".."Z14".
function zoneNumericId(zoneId: string): number {
  return parseInt(zoneId.replace(/\D/g, ""), 10);
}
