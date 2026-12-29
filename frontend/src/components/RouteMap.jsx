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

function validCoordinates(pair) {
  const [lat, lng] = pair || []
  return lat !== '' && lng !== '' && Number.isFinite(Number(lat)) && Number.isFinite(Number(lng))
    && Number(lat) >= -90 && Number(lat) <= 90 && Number(lng) >= -180 && Number(lng) <= 180
}

export default function RouteMap({ route, reading, editable, draftOrigin, draftDestination, showDraft, onMapSelect }) {
  const geometry = Array.isArray(route?.geometry) ? route.geometry : []
  const position = validPosition(reading) ? [reading.lat, reading.lng] : null
  const destination = route ? [route.dest_lat, route.dest_lng] : null
  const draftOriginPoint = showDraft && validCoordinates(draftOrigin) ? draftOrigin.map(Number) : null
  const draftDestinationPoint = showDraft && validCoordinates(draftDestination) ? draftDestination.map(Number) : null
  const center = useMemo(() => position || geometry[0] || draftOriginPoint || draftDestinationPoint || destination || DEFAULT_CENTER,
    [position, geometry, draftOriginPoint, draftDestinationPoint, destination])

  return (
    <section className="panel map-panel route-map-panel" aria-label="Transport route map">
      <div className="panel-header">
        <h2>Live GPS Tracking and route</h2>
      </div>
      <MapContainer key={route?.fetched_at || 'no-route'} center={center} zoom={13} scrollWheelZoom className="map-container">
        <TileLayer url={TILE_URL} attribution={ATTRIBUTION} />
        <MapClickHandler enabled={editable} onSelect={onMapSelect} />
        {geometry.length > 1 && <Polyline positions={geometry} pathOptions={{ color: '#00c3ff', weight: 4, opacity: 0.85 }} />}
        {draftOriginPoint && draftDestinationPoint && <Polyline positions={[draftOriginPoint, draftDestinationPoint]}
          pathOptions={{ color: '#f2b84b', weight: 3, dashArray: '6 8', opacity: 0.9 }} />}
        {draftOriginPoint && <CircleMarker center={draftOriginPoint} radius={7} pathOptions={{ color: '#ffffff', weight: 2, fillColor: '#28c779', fillOpacity: 1 }}>
          <Popup>Selected start</Popup>
        </CircleMarker>}
        {draftDestinationPoint && <CircleMarker center={draftDestinationPoint} radius={7} pathOptions={{ color: '#ffffff', weight: 2, fillColor: '#ff3d5a', fillOpacity: 1 }}>
          <Popup>Selected destination</Popup>
        </CircleMarker>}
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
      {editable && <small className="route-map-hint">Click the map to set the point selected above. Green marks the start; red marks the destination.</small>}
    </section>
  )
}
