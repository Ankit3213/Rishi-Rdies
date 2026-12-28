import React, { useMemo } from 'react';
import { Platform, StyleSheet, Text, View } from 'react-native';
import MapView, { Marker, UrlTile, type Region } from 'react-native-maps';
import type { RideMapProps } from './ride-map-types';

const colors = {
  pickup: '#18734F',
  destination: '#D9534F',
  driver: '#2476C5',
  passenger: '#E7A80B',
};

export default function RideMap({ pickup, destination, driver, passenger, height = 220 }: RideMapProps) {
  const region = useMemo(() => regionForPoints([pickup, destination, driver, passenger]), [
    pickup?.latitude,
    pickup?.longitude,
    destination?.latitude,
    destination?.longitude,
    driver?.latitude,
    driver?.longitude,
    passenger?.latitude,
    passenger?.longitude,
  ]);

  if (!region) return null;

  return (
    <View style={[styles.container, { height }]}>
      <MapView
        style={StyleSheet.absoluteFill}
        initialRegion={region}
        mapType={Platform.OS === 'android' ? 'none' : 'standard'}
        showsUserLocation={false}
        toolbarEnabled={false}
      >
        <UrlTile
          urlTemplate="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
          maximumZ={19}
          tileSize={256}
          zIndex={2}
        />
        {pickup && <Marker coordinate={pickup} title={`Pickup: ${pickup.label}`} pinColor={colors.pickup} />}
        {destination && <Marker coordinate={destination} title={`Destination: ${destination.label}`} pinColor={colors.destination} />}
        {driver && <Marker coordinate={driver} title={driver.label || 'Driver'} pinColor={colors.driver} />}
        {passenger && <Marker coordinate={passenger} title={passenger.label || 'Passenger'} pinColor={colors.passenger} />}
      </MapView>
      <Text style={styles.attribution}>© OpenStreetMap contributors</Text>
    </View>
  );
}

function regionForPoints(points: Array<RideMapProps['pickup']>): Region | null {
  const validPoints = points.filter((point): point is NonNullable<typeof point> => Boolean(point));
  if (validPoints.length === 0) return null;
  const latitudes = validPoints.map((point) => point.latitude);
  const longitudes = validPoints.map((point) => point.longitude);
  const latitudeSpan = Math.max(...latitudes) - Math.min(...latitudes);
  const longitudeSpan = Math.max(...longitudes) - Math.min(...longitudes);
  return {
    latitude: (Math.max(...latitudes) + Math.min(...latitudes)) / 2,
    longitude: (Math.max(...longitudes) + Math.min(...longitudes)) / 2,
    latitudeDelta: Math.max(0.015, latitudeSpan * 1.6),
    longitudeDelta: Math.max(0.015, longitudeSpan * 1.6),
  };
}

const styles = StyleSheet.create({
  container: {
    overflow: 'hidden',
    borderRadius: 12,
    backgroundColor: '#E9ECEF',
    marginTop: 12,
  },
  attribution: {
    position: 'absolute',
    right: 6,
    bottom: 4,
    paddingHorizontal: 4,
    backgroundColor: 'rgba(255,255,255,0.82)',
    color: '#31584A',
    fontSize: 9,
  },
});
