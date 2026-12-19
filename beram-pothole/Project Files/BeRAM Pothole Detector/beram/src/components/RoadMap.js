"use client";

import "leaflet/dist/leaflet.css";
import { useEffect, useRef } from "react";
import L from "leaflet";
import {
  DEFAULT_MAP_CENTER,
  resolveImageUrl,
  resolveSeverityStyle,
} from "@/lib/config";

function escapeHtml(input) {
  return String(input ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function safeCoords(report) {
  const lat = Number(report?.latitude);
  const lon = Number(report?.longitude);
  if (
    !Number.isFinite(lat) ||
    !Number.isFinite(lon) ||
    lat < -90 ||
    lat > 90 ||
    lon < -180 ||
    lon > 180
  ) {
    return null;
  }
  return [lat, lon];
}

function formatReportTime(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Unknown" : date.toLocaleString();
}

export default function RoadMap({ reports, selectedReportId }) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const markersLayerRef = useRef(null);
  const roadHealthLayerRef = useRef(null);
  const markerByIdRef = useRef({});
  const centeredOnceRef = useRef(false);

  // Initialize Leaflet map once
  useEffect(() => {
    const container = containerRef.current;
    if (!container || mapRef.current) return;

    const streetLayer = L.tileLayer(
      "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
      { attribution: "Tiles © Esri", maxZoom: 19 }
    );

    const satelliteLayer = L.tileLayer(
      "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      { attribution: "Tiles © Esri", maxZoom: 19 }
    );

    const map = L.map(container, {
      center: DEFAULT_MAP_CENTER,
      zoom: 14,
      layers: [streetLayer],
    });

    L.control
      .layers({ "Street Map": streetLayer, Satellite: satelliteLayer })
      .addTo(map);

    roadHealthLayerRef.current = L.layerGroup().addTo(map);
    markersLayerRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;

    const resizeTimer = setTimeout(() => map.invalidateSize(), 100);

    const markers = markerByIdRef.current;
    return () => {
      clearTimeout(resizeTimer);
      map.remove();
      mapRef.current = null;
      markersLayerRef.current = null;
      roadHealthLayerRef.current = null;
      Object.keys(markers).forEach((key) => delete markers[key]);
      centeredOnceRef.current = false;
    };
  }, []);

  // Re-render markers & road-health segments whenever reports change
  useEffect(() => {
    const map = mapRef.current;
    const markersLayer = markersLayerRef.current;
    const roadHealthLayer = roadHealthLayerRef.current;
    if (!map || !markersLayer || !roadHealthLayer) return;

    markersLayer.clearLayers();
    roadHealthLayer.clearLayers();
    markerByIdRef.current = {};

    const validReports = [];
    (Array.isArray(reports) ? reports : []).forEach((report, index) => {
      const coords = safeCoords(report);
      if (!coords || !report) return;
      validReports.push({
        report,
        coords,
        id: report.id ?? `report-${index}`,
      });
    });

    if (validReports.length === 0) {
      centeredOnceRef.current = false;
      return;
    }

    if (!centeredOnceRef.current) {
      const latest = validReports[validReports.length - 1];
      map.setView(latest.coords, 16);
      centeredOnceRef.current = true;
    }

    for (let i = 1; i < validReports.length; i++) {
      const prev = validReports[i - 1];
      const curr = validReports[i];
      const segColor = resolveSeverityStyle(curr.report.severity).color;
      L.polyline([prev.coords, curr.coords], {
        color: segColor,
        weight: 5,
        opacity: 0.8,
      }).addTo(roadHealthLayer);
    }

    validReports.forEach(({ report, coords, id }) => {
      const style = resolveSeverityStyle(report.severity);
      const marker = L.circleMarker(coords, {
        radius: 9,
        fillColor: style.color,
        color: "#ffffff",
        weight: 2,
        fillOpacity: 0.9,
      });

      const typeLabel =
        typeof report.type === "string" && report.type
          ? report.type.toUpperCase()
          : "UNKNOWN";
      const safeType = escapeHtml(typeLabel);
      const safeSeverity = escapeHtml(
        typeof report.severity === "string" && report.severity
          ? report.severity
          : "unknown"
      );
      const confidence = Number(report.confidence);
      const confidenceText = Number.isFinite(confidence)
        ? `${(confidence * 100).toFixed(1)}%`
        : "N/A";
      const imageSrc =
        typeof report.image_url === "string" && report.image_url
          ? escapeHtml(resolveImageUrl(report.image_url))
          : "";

      marker.bindPopup(`
        <div style="color:#0f172a;font-size:12px;line-height:1.4;">
          <strong>${safeType}</strong> (${safeSeverity})<br/>
          Conf: ${confidenceText}<br/>
          Coords: ${coords[0].toFixed(5)}, ${coords[1].toFixed(5)}<br/>
          Time: ${escapeHtml(formatReportTime(report.timestamp))}<br/>
          ${imageSrc ? `<img src="${imageSrc}" alt="${safeType}" style="width:220px;border-radius:6px;margin-top:6px;display:block;" />` : ""}
        </div>
      `);

      marker.addTo(markersLayer);
      markerByIdRef.current[id] = marker;
    });
  }, [reports]);

  // Fly to and open popup when a report card is clicked
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !selectedReportId) return;
    const report = (Array.isArray(reports) ? reports : []).find(
      (r) => r?.id === selectedReportId
    );
    const coords = safeCoords(report);
    const marker = markerByIdRef.current[selectedReportId];
    if (!report || !coords || !marker) return;

    map.flyTo(coords, 17, { duration: 0.6 });
    marker.openPopup();
  }, [selectedReportId, reports]);

  return (
    <div
      ref={containerRef}
      className="z-0 h-[76vh] min-h-[420px] w-full overflow-hidden rounded-xl border border-slate-800"
    />
  );
}
