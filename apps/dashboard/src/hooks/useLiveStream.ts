import { useEffect, useRef, useState } from "react";
import type { Alert, SimMessage, StreamMessage, ZoneState } from "../types";

export type ConnectionStatus = "connecting" | "open" | "closed";

const RECONNECT_DELAY_MS = 1500;

/** Owns the WS /v1/stream connection: keeps the latest ZoneState per zone,
 * the open alerts, and the latest sim status, and reconnects on drop.
 * PRD §11.4. */
export function useLiveStream() {
  const [zones, setZones] = useState<Record<string, ZoneState>>({});
  const [alerts, setAlerts] = useState<Record<string, Alert>>({});
  const [sim, setSim] = useState<SimMessage | null>(null);
  const [status, setStatus] = useState<ConnectionStatus>("connecting");
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    let cancelled = false;
    let reconnectTimer: ReturnType<typeof setTimeout>;

    function connect() {
      if (cancelled) return;
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/v1/stream`);
      wsRef.current = ws;
      setStatus("connecting");

      // The server primes each new connection with the current picture, so a
      // reconnect must not merge stale alerts into the fresh set.
      ws.onopen = () => {
        setAlerts({});
        setStatus("open");
      };
      ws.onmessage = (ev) => {
        const msg: StreamMessage = JSON.parse(ev.data);
        if (msg.type === "tick") {
          setZones((prev) => {
            const next = { ...prev };
            for (const z of msg.zones) next[z.zone_id] = z;
            return next;
          });
        } else if (msg.type === "alert") {
          setAlerts((prev) => {
            const next = { ...prev };
            // A closed alert leaves the board; the server keeps the record.
            if (msg.event === "closed") delete next[msg.alert.id];
            else next[msg.alert.id] = msg.alert;
            return next;
          });
        } else if (msg.type === "sim") {
          setSim(msg);
        }
      };
      ws.onclose = () => {
        setStatus("closed");
        if (!cancelled) reconnectTimer = setTimeout(connect, RECONNECT_DELAY_MS);
      };
      ws.onerror = () => ws.close();
    }

    connect();
    return () => {
      cancelled = true;
      clearTimeout(reconnectTimer);
      wsRef.current?.close();
    };
  }, []);

  const activeAlerts = Object.values(alerts).sort((a, b) => b.crs - a.crs);
  return { zones, alerts: activeAlerts, sim, status };
}
