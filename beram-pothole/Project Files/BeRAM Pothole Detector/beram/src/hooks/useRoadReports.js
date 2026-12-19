"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { clearReports, fetchReports } from "@/lib/api";
import { WS_URL } from "@/lib/config";

export function useRoadReports() {
  const [reports, setReports] = useState([]);
  const [wsStatus, setWsStatus] = useState("connecting");
  const [wsCloseCode, setWsCloseCode] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const wsRef = useRef(null);
  const pendingLiveRef = useRef(null);
  const fetchGenRef = useRef(0);
  const initialFailedRef = useRef(false);

  useEffect(() => {
    let cancelled = false;
    let reconnectTimer = null;
    let retryDelay = 2000;
    let hadDisconnect = false;

    const resetLocalReports = () => {
      fetchGenRef.current += 1;
      pendingLiveRef.current = null;
      setReports([]);
      setLoading(false);
    };

    const loadInitial = async () => {
      const requestId = ++fetchGenRef.current;
      const pending = new Map();
      pendingLiveRef.current = pending;

      try {
        const data = await fetchReports();
        if (cancelled || requestId !== fetchGenRef.current) return;
        setReports(() => {
          const merged = new Map();
          for (const report of data) {
            if (report && typeof report === "object" && report.id != null) {
              merged.set(report.id, report);
            }
          }
          for (const [id, report] of pending) {
            if (!merged.has(id)) merged.set(id, report);
          }
          return Array.from(merged.values());
        });
        initialFailedRef.current = false;
        setError(null);
      } catch (err) {
        if (!cancelled && requestId === fetchGenRef.current) {
          initialFailedRef.current = true;
          setError(err instanceof Error ? err.message : "Failed to load reports");
        }
      } finally {
        if (requestId === fetchGenRef.current) {
          pendingLiveRef.current = null;
          if (!cancelled) setLoading(false);
        }
      }
    };

    const connectWs = (isReconnect = false) => {
      if (cancelled) return;
      if (isReconnect) setWsStatus("connecting");

      let ws;
      try {
        ws = new WebSocket(WS_URL);
      } catch {
        setWsStatus("disconnected");
        reconnectTimer = setTimeout(() => connectWs(true), retryDelay);
        retryDelay = Math.min(retryDelay * 1.5, 10000);
        return;
      }
      wsRef.current = ws;

      ws.onopen = () => {
        if (cancelled || wsRef.current !== ws) return;
        setWsStatus("connected");
        setWsCloseCode(null);
        retryDelay = 2000;
        if (hadDisconnect || initialFailedRef.current) {
          hadDisconnect = false;
          void loadInitial();
        }
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg?.event === "new_report" && msg.report && typeof msg.report === "object") {
            const incoming = msg.report;
            if (pendingLiveRef.current && incoming.id != null) {
              pendingLiveRef.current.set(incoming.id, incoming);
            }
            setReports((prev) => {
              if (incoming.id == null) return [...prev, incoming];
              const exists = prev.some((r) => r?.id === incoming.id);
              return exists
                ? prev.map((r) => (r?.id === incoming.id ? incoming : r))
                : [...prev, incoming];
            });
          } else if (msg?.event === "reset") {
            resetLocalReports();
          }
        } catch {
          // Ignore malformed WS messages
        }
      };

      ws.onclose = (event) => {
        if (cancelled) return;
        if (wsRef.current === ws) wsRef.current = null;
        hadDisconnect = true;
        setWsStatus("disconnected");
        setWsCloseCode(event?.code ?? null);
        if (reconnectTimer) clearTimeout(reconnectTimer);
        const delay = retryDelay;
        retryDelay = Math.min(retryDelay * 1.5, 10000);
        reconnectTimer = setTimeout(() => connectWs(true), delay);
      };

      ws.onerror = () => {
        try {
          ws.close();
        } catch {
          // Ignore close errors
        }
      };
    };

    void loadInitial();
    connectWs();

    return () => {
      cancelled = true;
      fetchGenRef.current += 1;
      pendingLiveRef.current = null;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      const ws = wsRef.current;
      wsRef.current = null;
      if (ws) {
        ws.onopen = null;
        ws.onmessage = null;
        ws.onclose = null;
        ws.onerror = null;
        try {
          ws.close();
        } catch {
          // Ignore close errors
        }
      }
    };
  }, []);

  const handleClear = useCallback(async () => {
    try {
      await clearReports();
      fetchGenRef.current += 1;
      pendingLiveRef.current = null;
      setReports([]);
      setLoading(false);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to clear reports");
    }
  }, []);

  return {
    reports,
    wsStatus,
    wsCloseCode,
    loading,
    error,
    clearAll: handleClear,
  };
}
