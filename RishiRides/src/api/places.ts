import type { RideCoordinates } from './rides';

export type PlaceSearchResult = {
  id: string;
  label: string;
  coordinates: RideCoordinates;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export async function searchPlaces(
  query: string,
  around?: RideCoordinates | null,
): Promise<PlaceSearchResult[]> {
  const params = new URLSearchParams({ q: query.trim(), limit: '5' });
  if (around) {
    params.set('lat', String(around.latitude));
    params.set('lon', String(around.longitude));
  }
  const response = await fetch(`https://photon.komoot.io/api/?${params.toString()}`);
  if (!response.ok) {
    throw new Error('Place search is temporarily unavailable. Try again or enter the address.');
  }

  const payload: unknown = await response.json();
  if (!isRecord(payload) || !Array.isArray(payload.features)) {
    throw new Error('Place search returned an invalid response.');
  }

  return payload.features.flatMap((feature, index) => {
    if (!isRecord(feature) || !isRecord(feature.geometry) || !Array.isArray(feature.geometry.coordinates)
      || !isRecord(feature.properties)) {
      return [];
    }
    const [longitude, latitude] = feature.geometry.coordinates;
    if (typeof latitude !== 'number' || typeof longitude !== 'number'
      || latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) {
      return [];
    }
    const labelParts = ['name', 'street', 'city', 'district', 'state', 'country']
      .map((key) => feature.properties?.[key])
      .filter((part): part is string => typeof part === 'string' && part.trim().length > 0)
      .map((part) => part.trim())
      .filter((part, partIndex, parts) => parts.indexOf(part) === partIndex);
    if (labelParts.length === 0) return [];
    const id = typeof feature.properties.osm_id === 'number'
      ? `${String(feature.properties.osm_type)}-${feature.properties.osm_id}`
      : `${labelParts.join('-')}-${index}`;
    return [{
      id,
      label: labelParts.join(', '),
      coordinates: { latitude, longitude },
    }];
  });
}
