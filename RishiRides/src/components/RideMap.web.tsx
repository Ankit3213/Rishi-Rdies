import { CircleMarker, MapContainer, TileLayer, Tooltip, ZoomControl, useMap } from 'react-leaflet';
import { useEffect, useMemo, useState } from 'react';
import type { CSSProperties } from 'react';
import type { RideMapProps } from './ride-map-types';

const stylesheetUrl = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.css';

export default function RideMap({ pickup, destination, driver, passenger, height = 220 }: RideMapProps) {
  const [stylesheetStatus, setStylesheetStatus] = useState<'loading' | 'loaded' | 'error'>('loading');
  const points = [pickup, destination, driver, passenger].filter((point) => point !== null && point !== undefined);
  const center = useMemo<[number, number] | null>(() => {
    if (points.length === 0) return null;
    return [
      points.reduce((sum, point) => sum + point.latitude, 0) / points.length,
      points.reduce((sum, point) => sum + point.longitude, 0) / points.length,
    ];
  }, [
    pickup?.latitude,
    pickup?.longitude,
    destination?.latitude,
    destination?.longitude,
    driver?.latitude,
    driver?.longitude,
    passenger?.latitude,
    passenger?.longitude,
  ]);

  useEffect(() => {
    const stylesheet = document.createElement('link');
    stylesheet.rel = 'stylesheet';
    stylesheet.href = stylesheetUrl;
    stylesheet.onload = () => setStylesheetStatus('loaded');
    stylesheet.onerror = () => setStylesheetStatus('error');
    document.head.append(stylesheet);
    return () => stylesheet.remove();
  }, []);

  if (!center) return null;
  const containerStyle = { ...mapStyle, height };
  if (stylesheetStatus === 'error') {
    return <div role="alert" style={containerStyle}>Map styles could not load. Check your internet connection.</div>;
  }
  if (stylesheetStatus === 'loading') {
    return <div aria-label="Loading ride map" style={containerStyle} />;
  }

  return (
    <div style={containerStyle}>
      <MapContainer center={center} zoom={14} zoomControl={false} attributionControl={false} style={mapFillStyle}>
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
          maxZoom={19}
        />
        <ZoomControl position="bottomright" />
        <MapCamera center={center} />
        {pickup && <RideMarker point={pickup} color="#18734F" />}
        {destination && <RideMarker point={destination} color="#D9534F" />}
        {driver && <RideMarker point={driver} color="#2476C5" />}
        {passenger && <RideMarker point={passenger} color="#E7A80B" />}
      </MapContainer>
      <span style={attributionStyle}>© OpenStreetMap contributors</span>
    </div>
  );
}

function RideMarker({ point, color }: { point: NonNullable<RideMapProps['pickup']>; color: string }) {
  return (
    <CircleMarker
      center={[point.latitude, point.longitude]}
      radius={9}
      pathOptions={{ color: '#FFFFFF', weight: 3, fillColor: color, fillOpacity: 1 }}
    >
      <Tooltip direction="top">{point.label}</Tooltip>
    </CircleMarker>
  );
}

function MapCamera({ center }: { center: [number, number] }) {
  const map = useMap();
  useEffect(() => {
    map.setView(center, Math.max(map.getZoom(), 14), { animate: false });
  }, [center[0], center[1], map]);
  return null;
}

const mapStyle: CSSProperties = {
  position: 'relative',
  width: '100%',
  overflow: 'hidden',
  borderRadius: 12,
  backgroundColor: '#E9ECEF',
  marginTop: 12,
};

const mapFillStyle: CSSProperties = {
  position: 'absolute',
  inset: 0,
};

const attributionStyle: CSSProperties = {
  position: 'absolute',
  right: 6,
  bottom: 4,
  zIndex: 500,
  padding: '2px 4px',
  borderRadius: 3,
  backgroundColor: 'rgba(255,255,255,0.82)',
  color: '#31584A',
  fontSize: 9,
};
