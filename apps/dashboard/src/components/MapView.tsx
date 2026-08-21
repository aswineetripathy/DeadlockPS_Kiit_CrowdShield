import { LngLatBounds, Map as MapLibreMap, Marker, setWorkerUrl } from "maplibre-gl";
import type { LngLatLike, MapGeoJSONFeature, MapLayerMouseEvent, StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useRef } from "react";
import { makeLocalFrame, ringCentroid } from "../lib/geo";
import { ParticleSystem } from "../lib/particles";
import { densityColor, levelOf, LEVEL_COLOR } from "../lib/risk";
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

export interface MapLayers {
  fillMode: "risk" | "heat";
  showFlow: boolean;
  showCamera: boolean;
}

export const DEFAULT_MAP_LAYERS: MapLayers = { fillMode: "risk", showFlow: false, showCamera: true };

interface Props {
  twin: TwinVenue;
  zones: Record<string, ZoneState>;
  onHoverZone: (zoneId: string | null) => void;
  layers: MapLayers;
}

// Blank offline style — no external tile/glyph host. This is a fictional
// venue plotted in its own local frame; a real basemap would add nothing
// but a network dependency the demo shouldn't need.
const BLANK_STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: "bg", type: "background", paint: { "background-color": "#0b1016" } }],
};

/** Paint every zone polygon from its current risk level or density,
 * depending on the layer toggle's fill mode (PRD §9.1 task 4.2). Split out
 * because it has to run from two places: the live-state effect, and the
 * map's own `load` handler — see the comment at the call site there. */
function paintZones(map: MapLibreMap, twin: TwinVenue, zones: Record<string, ZoneState>, fillMode: "risk" | "heat") {
  for (const z of twin.zones) {
    const s = zones[z.id];
    const color = fillMode === "heat" ? densityColor(s?.density ?? 0) : LEVEL_COLOR[levelOf(s)];
    map.setFeatureState({ source: "zones", id: zoneNumericId(z.id) }, { color, density: s?.density ?? 0 });
  }
}

export function MapView({ twin, zones, onHoverZone, layers }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const particlesRef = useRef<ParticleSystem | null>(null);
  const markersRef = useRef<Marker[]>([]);
  const repaintPumpRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const zonesRef = useRef(zones);
  zonesRef.current = zones;
  const layersRef = useRef(layers);
  layersRef.current = layers;
  const frameRef = useRef(makeLocalFrame(twin.origin_lon, twin.origin_lat));

  // Map + zone layers — created once per twin.
  useEffect(() => {
    if (!containerRef.current) return;
    frameRef.current = makeLocalFrame(twin.origin_lon, twin.origin_lat);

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
      paintZones(map, twin, zonesRef.current, layersRef.current.fillMode);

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

      // Camera pins (PRD §9.1 task 4.2). The twin has no camera-position
      // field — a camera's calibration lives in data/calib/*.homography.json,
      // never exposed over the API — so this places a pin at the centroid of
      // whichever zone lists a "cam-*" source_id in its `sensors`, which is
      // the one thing the twin genuinely does say about where a camera is.
      for (const z of twin.zones) {
        const camera = z.sensors.find((s) => s.startsWith("cam-"));
        if (!camera) continue;
        const el = document.createElement("div");
        el.textContent = "📷";
        el.title = camera;
        el.style.fontSize = "16px";
        el.style.filter = "drop-shadow(0 1px 2px rgba(0,0,0,0.6))";
        el.style.cursor = "default";
        el.style.display = layersRef.current.showCamera ? "block" : "none";
        el.dataset.cameraPin = "true";
        const marker = new Marker({ element: el, anchor: "center" }).setLngLat(ringCentroid(z.polygon)).addTo(map);
        markersRef.current.push(marker);
      }

      // Pump a few repaints after load, or the map can come up blank.
      //
      // The failure is intermittent and looks like missing data rather than
      // a paint bug: `isStyleLoaded()` is true, the source and all three
      // layers exist, all 14 features answer `queryRenderedFeatures`, the
      // centre and zoom are right — and the canvas is empty. `loaded()` is
      // false, and a single `triggerRepaint()` fills it in immediately, so
      // the frame is simply never scheduled.
      //
      // A live tick hides it: `paintZones` sets feature state, which
      // schedules a repaint. But seeking to an alert leaves the simulator
      // *paused*, no tick is coming, and that is the one frame the whole
      // demo is built around — so it strands exactly where it matters.
      //
      // Hooking `sourcedata`/`isSourceLoaded` was not reliable enough (it
      // still came up blank about one load in two), so this brute-forces
      // the first ~3 s instead: ~12 repaint requests, self-cancelling, and
      // a no-op on a map that is already drawing. `resize()` rides along
      // because the pane's height changes after construction — an open
      // alert adds a strip above it.
      const pump = setInterval(() => map.triggerRepaint(), 250);
      repaintPumpRef.current = pump;
      setTimeout(() => clearInterval(pump), 3000);
      map.resize();
      map.triggerRepaint();
    });

    particlesRef.current = new ParticleSystem(twin.zones, twin.origin_lon, twin.origin_lat);

    return () => {
      if (repaintPumpRef.current) clearInterval(repaintPumpRef.current);
      repaintPumpRef.current = null;
      for (const m of markersRef.current) m.remove();
      markersRef.current = [];
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [twin]);

  // Live zone-state -> feature-state color updates, and fill-mode changes.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !map.isStyleLoaded() || !map.getSource("zones")) return;
    paintZones(map, twin, zones, layers.fillMode);
  }, [zones, twin, layers.fillMode]);

  // Camera pin visibility.
  useEffect(() => {
    for (const marker of markersRef.current) {
      marker.getElement().style.display = layers.showCamera ? "block" : "none";
    }
  }, [layers.showCamera]);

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
    const centroids = twin.zones.map((z) => ({ id: z.id, center: ringCentroid(z.polygon) as [number, number] }));
    const ARROW_LOOKAHEAD_S = 6; // how far, in real seconds of travel, the arrow's length represents

    function resize() {
      const { clientWidth, clientHeight } = containerRef.current!;
      c0.width = clientWidth * devicePixelRatio;
      c0.height = clientHeight * devicePixelRatio;
      c0.style.width = `${clientWidth}px`;
      c0.style.height = `${clientHeight}px`;
      // MapLibre tracks its own container, but only once the browser has
      // told it to; asking explicitly keeps the two canvases in step within
      // the same frame, which is what the particle overlay needs — it
      // projects through `map.project()`, so a map that thinks it is 66 px
      // taller than it is puts every particle 66 px out of register with the
      // polygon it is supposed to be inside.
      m.resize();
    }
    resize();
    // The pane resizes without the *window* resizing: an alert strip
    // appearing is a layout change, and an alert appearing is the one moment
    // this map has to be right. Watching the container catches that, the
    // seek banner, and an ordinary window resize with one observer.
    const observer = new ResizeObserver(resize);
    observer.observe(containerRef.current!);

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
      if (layersRef.current.showFlow) {
        ctx.save();
        ctx.scale(devicePixelRatio, devicePixelRatio);
        ctx.strokeStyle = "#e8edf2cc";
        ctx.fillStyle = "#e8edf2cc";
        ctx.lineWidth = 1.5;
        for (const { id, center } of centroids) {
          const [vx, vy] = zonesRef.current[id]?.velocity ?? [0, 0];
          const speed = Math.hypot(vx, vy);
          if (speed < 0.05) continue;
          const [cx, cy] = frameRef.current.toLocalM(center[0], center[1]);
          const tipLonLat = frameRef.current.toLonLat(cx + vx * ARROW_LOOKAHEAD_S, cy + vy * ARROW_LOOKAHEAD_S);
          const from = m.project(center as LngLatLike);
          const to = m.project(tipLonLat as LngLatLike);
          drawArrow(ctx, from.x, from.y, to.x, to.y);
        }
        ctx.restore();
      }

      ctx.restore();
      raf = requestAnimationFrame(draw);
    }
    raf = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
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

/** A line with a small triangular head, in screen-pixel space. Used for the
 * "Flow" layer (PRD §9.1 task 4.2) — v-bar per zone, drawn from its
 * centroid, oriented and scaled by the fused velocity `MapView`'s draw loop
 * already reads off `ZoneState` every frame. */
function drawArrow(ctx: CanvasRenderingContext2D, x1: number, y1: number, x2: number, y2: number) {
  const angle = Math.atan2(y2 - y1, x2 - x1);
  const headLength = 6;
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(x2, y2);
  ctx.lineTo(x2 - headLength * Math.cos(angle - Math.PI / 6), y2 - headLength * Math.sin(angle - Math.PI / 6));
  ctx.lineTo(x2 - headLength * Math.cos(angle + Math.PI / 6), y2 - headLength * Math.sin(angle + Math.PI / 6));
  ctx.closePath();
  ctx.fill();
}
