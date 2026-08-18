import type { Zone, ZoneState } from "../types";
import { makeLocalFrame, pointInRing } from "./geo";

interface Particle {
  zoneId: string;
  x: number; // local metres
  y: number;
  age: number;
  lifetime: number;
}

const MAX_PER_ZONE = 36;
const MIN_PER_ZONE = 6;
const AREA_PER_PARTICLE = 350; // m^2 — denser zones get more particles, capped
const JITTER_MS = 0.15; // m/s — small random walk so motion doesn't look robotic
const MIN_LIFETIME_S = 8;
const MAX_LIFETIME_S = 20;

/** Advects small dots through each zone along its live velocity vector —
 * a direct, honest rendering of the CTM's own flow field (PRD §4.3's
 * "visual honesty" note: this is a particle *rendering* of zone-level flow,
 * not a per-agent simulation). Local-metre space throughout; the caller
 * converts to lon/lat for drawing via the same origin-based frame used
 * to build the twin. */
export class ParticleSystem {
  private particles: Particle[] = [];
  private frame: ReturnType<typeof makeLocalFrame>;
  private zoneRings: Record<string, [number, number][]> = {};
  private zoneBounds: Record<string, [number, number, number, number]> = {};
  private velocity: Record<string, [number, number]> = {};

  constructor(zones: Zone[], originLon: number, originLat: number) {
    this.frame = makeLocalFrame(originLon, originLat);
    for (const z of zones) {
      const ring = z.polygon.map(([lon, lat]) => this.frame.toLocalM(lon, lat));
      this.zoneRings[z.id] = ring;
      const xs = ring.map((p) => p[0]);
      const ys = ring.map((p) => p[1]);
      this.zoneBounds[z.id] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
      const target = Math.round(Math.min(MAX_PER_ZONE, Math.max(MIN_PER_ZONE, z.area_m2 / AREA_PER_PARTICLE)));
      for (let i = 0; i < target; i++) this.particles.push(this.spawn(z.id));
    }
  }

  setVelocities(states: Record<string, ZoneState>) {
    for (const [id, s] of Object.entries(states)) this.velocity[id] = s.velocity;
  }

  private spawn(zoneId: string): Particle {
    const [xmin, xmax, ymin, ymax] = this.zoneBounds[zoneId];
    const ring = this.zoneRings[zoneId];
    let x = 0,
      y = 0;
    for (let tries = 0; tries < 20; tries++) {
      x = xmin + Math.random() * (xmax - xmin);
      y = ymin + Math.random() * (ymax - ymin);
      if (pointInRing([x, y], ring)) break;
    }
    return { zoneId, x, y, age: 0, lifetime: MIN_LIFETIME_S + Math.random() * (MAX_LIFETIME_S - MIN_LIFETIME_S) };
  }

  step(dtSeconds: number) {
    for (let i = 0; i < this.particles.length; i++) {
      const p = this.particles[i];
      const [vx, vy] = this.velocity[p.zoneId] ?? [0, 0];
      p.x += (vx + (Math.random() - 0.5) * JITTER_MS) * dtSeconds;
      p.y += (vy + (Math.random() - 0.5) * JITTER_MS) * dtSeconds;
      p.age += dtSeconds;
      const stillInside = pointInRing([p.x, p.y], this.zoneRings[p.zoneId]);
      if (p.age > p.lifetime || !stillInside) {
        this.particles[i] = this.spawn(p.zoneId);
      }
    }
  }

  /** Current particle positions as [lon, lat] for map projection. */
  positionsLonLat(): [number, number][] {
    return this.particles.map((p) => this.frame.toLonLat(p.x, p.y));
  }
}
