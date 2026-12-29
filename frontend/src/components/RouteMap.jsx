import { useMemo } from 'react'
import { CircleMarker, MapContainer, Polyline, Popup, TileLayer, useMapEvents } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'

const DEFAULT_CENTER = [19.076, 72.8777]
// The public tile provider's usage policy must be checked before deployment.
const TILE_URL = import.meta.env.VITE_MAP_TILE_URL || 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png'
const ATTRIBUTION = import.meta.env.VITE_MAP_ATTRIBUTION || '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'

function MapClickHandler({ enabled, onSelect }) {
  useMapEvents({
    click(event) {
      if (enabled) onSelect([event.latlng.lat, event.latlng.lng])
    },
  })
  return null
}

function validPosition(reading) {
  const lat = reading?.lat
  const lng = reading?.lng
  return Number.isFinite(lat) && Number.isFinite(lng) && lat >= -90 && lat <= 90
    && lng >= -180 && lng <= 180 && (lat !== 0 || lng !== 0)
}

export default function RouteMap({ route, reading, editable, onMapSelect }) {
  const geometry = Array.isArray(route?.geometry) ? route.geometry : []
  const position = validPosition(reading) ? [reading.lat, reading.lng] : null
  const destination = route ? [route.dest_lat, route.dest_lng] : null
  const center = useMemo(() => position || geometry[0] || destination || DEFAULT_CENTER, [position, geometry, destination])

  return (
    <section className="panel map-panel route-map-panel" aria-label="Transport route map">
      <div className="panel-header">
        <h2>Live GPS Tracking and route</h2>
      </div>
      <MapContainer key={route?.fetched_at || 'no-route'} center={center} zoom={13} scrollWheelZoom className="map-container">
        <TileLayer url={TILE_URL} attribution={ATTRIBUTION} />
        <MapClickHandler enabled={editable} onSelect={onMapSelect} />
        {geometry.length > 1 && <Polyline positions={geometry} pathOptions={{ color: '#00c3ff', weight: 4, opacity: 0.85 }} />}
        {position && <CircleMarker center={position} radius={8} pathOptions={{ color: '#ffffff', weight: 3, fillColor: '#00c3ff', fillOpacity: 1 }}>
          <Popup>Current position</Popup>
        </CircleMarker>}
        {route && <>
          <CircleMarker center={[route.origin_lat, route.origin_lng]} radius={6} pathOptions={{ color: '#ffffff', weight: 2, fillColor: '#00c3ff', fillOpacity: 1 }}>
            <Popup>Route origin</Popup>
          </CircleMarker>
          <CircleMarker center={destination} radius={7} pathOptions={{ color: '#ffffff', weight: 2, fillColor: '#ff3d5a', fillOpacity: 1 }}>
            <Popup>{route.dest_name || 'Destination'}</Popup>
          </CircleMarker>
        </>}
      </MapContainer>
      {editable && <small className="route-map-hint">Click the map to set coordinates. While pending, the first click sets origin and the next sets destination.</small>}
    </section>
  )
}
