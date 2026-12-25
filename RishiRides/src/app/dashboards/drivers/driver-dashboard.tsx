import { MaterialCommunityIcons } from '@expo/vector-icons';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Location from 'expo-location';
import { useRouter } from 'expo-router';
import React, { useEffect, useRef, useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import {
  acceptRide,
  getActiveDriverRides,
  getAvailableRides,
  getDriverEarnings,
  getDriverProfile,
  rejectRide,
  setDriverAvailability,
  updateDriverLocation,
  updateRideStatus,
  type DriverEarnings,
  type DriverProfile,
  type RideStatus,
} from '../../../api/driver';
import type { PassengerRide, RideCoordinates } from '../../../api/rides';
import { connectDriverOffers, connectRideUpdates } from '../../../api/realtime';

const activeStatuses = new Set(['accepted', 'driver_arriving', 'driver_arrived', 'in_progress']);

function nextRideStatus(status: string): Exclude<RideStatus, 'accepted'> | null {
  switch (status) {
    case 'accepted':
      return 'driver_arriving';
    case 'driver_arriving':
      return 'driver_arrived';
    case 'driver_arrived':
      return 'in_progress';
    case 'in_progress':
      return 'completed';
    default:
      return null;
  }
}

function readableStatus(status: string): string {
  return status.replace(/_/g, ' ');
}

export default function DriverDashboard() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const [token, setToken] = useState('');
  const [profile, setProfile] = useState<DriverProfile | null>(null);
  const [online, setOnline] = useState(false);
  const [availableRides, setAvailableRides] = useState<PassengerRide[]>([]);
  const [activeRide, setActiveRide] = useState<PassengerRide | null>(null);
  const [location, setLocation] = useState<RideCoordinates | null>(null);
  const [earnings, setEarnings] = useState<DriverEarnings | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [busyRideId, setBusyRideId] = useState('');
  const [notice, setNotice] = useState('');
  const locationSubscription = useRef<Location.LocationSubscription | null>(null);
  const rideSocket = useRef<WebSocket | null>(null);
  const latestLocation = useRef<RideCoordinates | null>(null);

  useEffect(() => {
    let active = true;
    AsyncStorage.multiGet(['isLoggedIn', 'userRole', 'authToken'])
      .then(async (entries) => {
        const values = Object.fromEntries(entries);
        if (values.isLoggedIn !== 'true' || values.userRole !== 'driver' || !values.authToken) {
          router.replace({ pathname: '/login', params: { role: 'driver' } });
          return;
        }

        const authToken = values.authToken;
        const [driver, activeRides, driverEarnings] = await Promise.all([
          getDriverProfile(authToken),
          getActiveDriverRides(authToken),
          getDriverEarnings(authToken),
        ]);
        if (!active) return;
        setToken(authToken);
        setProfile(driver);
        setOnline(driver.availability_status === 'online');
        setActiveRide(activeRides[0] ?? null);
        setEarnings(driverEarnings);
        setAuthReady(true);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setNotice(error instanceof Error ? error.message : 'Could not load the driver account.');
        setAuthReady(true);
      });

    return () => {
      active = false;
      locationSubscription.current?.remove();
      locationSubscription.current = null;
      rideSocket.current?.close();
      rideSocket.current = null;
    };
  }, [router]);

  useEffect(() => {
    if (
      !token
      || !online
      || profile?.profile_status !== 'approved'
      || (activeRide && activeStatuses.has(activeRide.ride_status))
    ) return;
    let mounted = true;
    let refreshTimer: ReturnType<typeof setInterval> | undefined;
    let socket: WebSocket | null = null;

    const refresh = async () => {
      try {
        const rides = await getAvailableRides(token);
        if (mounted) setAvailableRides(rides);
      } catch (error) {
        if (mounted) setNotice(error instanceof Error ? error.message : 'Could not refresh available rides.');
      }
    };

    void AsyncStorage.getItem('authToken')
      .then((latestToken) => {
        if (!mounted) return;
        socket = connectDriverOffers(latestToken || token, (event) => {
          if (event.type === 'ride:request:new') void refresh();
        }, (error) => {
          if (mounted) setNotice(error.message);
        });
      })
      .catch((error: unknown) => {
        if (mounted) setNotice(error instanceof Error ? error.message : 'Could not load the driver token.');
      });
    void refresh();
    refreshTimer = setInterval(() => void refresh(), 7000);

    return () => {
      mounted = false;
      if (refreshTimer) clearInterval(refreshTimer);
      socket?.close();
    };
  }, [activeRide?.id, activeRide?.ride_status, online, profile?.profile_status, token]);

  useEffect(() => {
    if (!token || !activeRide || !activeStatuses.has(activeRide.ride_status)) return;
    let mounted = true;
    let socket: WebSocket | null = null;
    void AsyncStorage.getItem('authToken')
      .then((latestToken) => {
        if (!mounted) return;
        socket = connectRideUpdates(latestToken || token, activeRide.id, (event, connectedSocket) => {
          if (event.type === 'authenticated' && latestLocation.current) {
            connectedSocket.send(JSON.stringify({
              type: 'driver:location:update',
              location: latestLocation.current,
            }));
          }
          if (event.type === 'ride:cancelled') {
            setActiveRide((current) => current ? { ...current, ride_status: 'cancelled' } : current);
          }
        }, (error) => {
          if (mounted) setNotice(error.message);
        });
        rideSocket.current = socket;
      })
      .catch((error: unknown) => {
        if (mounted) setNotice(error instanceof Error ? error.message : 'Could not load the driver token.');
      });

    return () => {
      mounted = false;
      socket?.close();
      if (rideSocket.current === socket) rideSocket.current = null;
    };
  }, [activeRide?.id, activeRide?.ride_status, token]);

  useEffect(() => {
    if (!token || !online) {
      locationSubscription.current?.remove();
      locationSubscription.current = null;
      return;
    }

    let mounted = true;
    const startTracking = async () => {
      try {
        const permission = await Location.requestForegroundPermissionsAsync();
        if (!mounted) return;
        if (!permission.granted) {
          setNotice('Location permission is required to receive nearby ride requests.');
          return;
        }
        const subscription = await Location.watchPositionAsync(
          {
            accuracy: Location.Accuracy.Balanced,
            timeInterval: 5000,
            distanceInterval: 10,
          },
          (position) => {
            const nextLocation = {
              latitude: position.coords.latitude,
              longitude: position.coords.longitude,
            };
            latestLocation.current = nextLocation;
            setLocation(nextLocation);
            void updateDriverLocation(token, nextLocation).catch((error: unknown) => {
              if (mounted) setNotice(error instanceof Error ? error.message : 'Could not update driver location.');
            });
            const socket = rideSocket.current;
            if (socket?.readyState === WebSocket.OPEN) {
              socket.send(JSON.stringify({
                type: 'driver:location:update',
                location: nextLocation,
              }));
            }
          },
        );
        if (!mounted) {
          subscription.remove();
          return;
        }
        locationSubscription.current?.remove();
        locationSubscription.current = subscription;
      } catch (error) {
        if (mounted) setNotice(error instanceof Error ? error.message : 'Could not start driver location tracking.');
      }
    };

    void startTracking();
    return () => {
      mounted = false;
      locationSubscription.current?.remove();
      locationSubscription.current = null;
    };
  }, [online, token]);

  const toggleAvailability = async () => {
    if (!token || !profile) return;
    setNotice('');
    try {
      if (online) {
        const updated = await setDriverAvailability(token, 'offline');
        setProfile(updated);
        setOnline(false);
        setAvailableRides([]);
        return;
      }
      if (profile.profile_status !== 'approved') {
        setNotice('Your driver account must be approved before you can go online.');
        return;
      }
      const permission = await Location.requestForegroundPermissionsAsync();
      if (!permission.granted) {
        setNotice('Location permission is required before going online.');
        return;
      }
      const current = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
      const currentLocation = {
        latitude: current.coords.latitude,
        longitude: current.coords.longitude,
      };
      await updateDriverLocation(token, currentLocation);
      const updated = await setDriverAvailability(token, 'online');
      latestLocation.current = currentLocation;
      setLocation(currentLocation);
      setProfile(updated);
      setOnline(true);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not update driver availability.');
    }
  };

  const handleAcceptRide = async (rideId: string) => {
    if (!token) return;
    setBusyRideId(rideId);
    setNotice('');
    try {
      const ride = await acceptRide(token, rideId);
      setActiveRide(ride);
      setAvailableRides([]);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not accept this ride.');
    } finally {
      setBusyRideId('');
    }
  };

  const handleRejectRide = async (rideId: string) => {
    if (!token) return;
    setBusyRideId(rideId);
    setNotice('');
    try {
      await rejectRide(token, rideId);
      setAvailableRides((current) => current.filter((ride) => ride.id !== rideId));
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not reject this ride.');
    } finally {
      setBusyRideId('');
    }
  };

  const advanceRide = async () => {
    if (!token || !activeRide) return;
    const next = nextRideStatus(activeRide.ride_status);
    if (!next) return;
    setBusyRideId(activeRide.id);
    setNotice('');
    try {
      const updated = await updateRideStatus(token, activeRide.id, next);
      setActiveRide(updated);
      if (next === 'completed') {
        setEarnings(await getDriverEarnings(token));
      }
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not update ride status.');
    } finally {
      setBusyRideId('');
    }
  };

  const logout = async () => {
    try {
      if (token && online) await setDriverAvailability(token, 'offline');
      locationSubscription.current?.remove();
      rideSocket.current?.close();
      await AsyncStorage.multiRemove(['isLoggedIn', 'userRole', 'userMobile', 'authToken', 'refreshToken']);
      router.replace('/landing');
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not safely sign out.');
    }
  };

  if (!authReady) {
    return (
      <View style={[styles.container, styles.centered, { paddingTop: insets.top }]}>
        <Text style={styles.muted}>Loading driver account…</Text>
      </View>
    );
  }

  return (
    <View style={[styles.container, { paddingTop: insets.top }]}>
      <ScrollView contentContainerStyle={styles.content} showsVerticalScrollIndicator={false}>
        <View style={styles.header}>
          <View>
            <Text style={styles.brand}>RishiRide Driver</Text>
            <Text style={styles.muted}>{profile?.full_name || 'Driver account'}</Text>
          </View>
          <Pressable accessibilityRole="button" onPress={logout} style={styles.iconButton}>
            <MaterialCommunityIcons name="logout" size={19} color={colors.red} />
          </Pressable>
        </View>

        {profile && profile.profile_status !== 'approved' && (
          <View style={styles.noticeCard}>
            <Text style={styles.cardTitle}>Verification pending</Text>
            <Text style={styles.muted}>Your account must be approved before you can receive ride requests.</Text>
          </View>
        )}

        <View style={styles.card}>
          <View style={styles.row}>
            <View>
              <Text style={styles.cardTitle}>Availability</Text>
              <Text style={styles.muted}>{online ? 'You are online for nearby rides' : 'You are currently offline'}</Text>
            </View>
            <Pressable
              accessibilityRole="switch"
              accessibilityState={{ checked: online, disabled: profile?.profile_status !== 'approved' }}
              style={[styles.toggle, online && styles.toggleOnline, profile?.profile_status !== 'approved' && styles.disabled]}
              onPress={() => void toggleAvailability()}
              disabled={profile?.profile_status !== 'approved'}
            >
              <Text style={[styles.toggleText, online && styles.toggleTextOnline]}>
                {online ? 'GO OFFLINE' : 'GO ONLINE'}
              </Text>
            </Pressable>
          </View>
        </View>

        {earnings && (
          <View style={styles.card}>
            <Text style={styles.cardTitle}>Earnings</Text>
            <View style={styles.earningsRow}>
              <Text style={styles.earningsAmount}>{earnings.currency} {earnings.total_earnings.toFixed(2)}</Text>
              <Text style={styles.muted}>{earnings.completed_rides} completed rides</Text>
            </View>
            <Text style={styles.muted}>Today: {earnings.currency} {earnings.today_earnings.toFixed(2)}</Text>
          </View>
        )}

        {activeRide && activeStatuses.has(activeRide.ride_status) ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>Current ride</Text>
            <Text style={styles.status}>{readableStatus(activeRide.ride_status)}</Text>
            <Text style={styles.routeLabel}>PICKUP</Text>
            <Text style={styles.routeValue}>{activeRide.pickup_location}</Text>
            <Text style={styles.routeLabel}>DESTINATION</Text>
            <Text style={styles.routeValue}>{activeRide.destination}</Text>
            {location && (
              <Text style={styles.muted}>
                Your live location: {location.latitude.toFixed(5)}, {location.longitude.toFixed(5)}
              </Text>
            )}
            {nextRideStatus(activeRide.ride_status) && (
              <Pressable
                accessibilityRole="button"
                style={[styles.primaryButton, busyRideId === activeRide.id && styles.disabled]}
                onPress={() => void advanceRide()}
                disabled={busyRideId === activeRide.id}
              >
                <Text style={styles.primaryButtonText}>
                  {busyRideId === activeRide.id ? 'Updating…' : `Mark ${readableStatus(nextRideStatus(activeRide.ride_status) ?? '')}`}
                </Text>
              </Pressable>
            )}
          </View>
        ) : (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>Nearby ride requests</Text>
            {!online && <Text style={styles.muted}>Go online to receive requests.</Text>}
            {online && availableRides.length === 0 && (
              <Text style={styles.muted}>No available rides nearby yet. Requests refresh automatically.</Text>
            )}
            {availableRides.map((ride) => (
              <View key={ride.id} style={styles.rideItem}>
                <Text style={styles.routeLabel}>PICKUP</Text>
                <Text style={styles.routeValue}>{ride.pickup_location}</Text>
                <Text style={styles.routeLabel}>DESTINATION</Text>
                <Text style={styles.routeValue}>{ride.destination}</Text>
                <Text style={styles.muted}>{ride.passenger_count} passenger(s)</Text>
                <View style={styles.actions}>
                  <Pressable
                    accessibilityRole="button"
                    style={[styles.primaryButton, busyRideId === ride.id && styles.disabled]}
                    onPress={() => void handleAcceptRide(ride.id)}
                    disabled={busyRideId === ride.id}
                  >
                    <Text style={styles.primaryButtonText}>{busyRideId === ride.id ? 'Please wait…' : 'Accept ride'}</Text>
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    style={[styles.secondaryButton, busyRideId === ride.id && styles.disabled]}
                    onPress={() => void handleRejectRide(ride.id)}
                    disabled={busyRideId === ride.id}
                  >
                    <Text style={styles.secondaryButtonText}>Decline</Text>
                  </Pressable>
                </View>
              </View>
            ))}
          </View>
        )}

        {!!notice && <Text accessibilityRole="alert" style={styles.error}>{notice}</Text>}
      </ScrollView>
    </View>
  );
}

const colors = {
  green: '#078653',
  text: '#18313A',
  muted: '#71838A',
  line: '#DCE8E1',
  red: '#B7463C',
};

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#F6FAF7' },
  centered: { alignItems: 'center', justifyContent: 'center' },
  content: { width: '92%', maxWidth: 760, alignSelf: 'center', paddingBottom: 32 },
  header: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingVertical: 18 },
  brand: { color: colors.text, fontSize: 22, fontWeight: '900' },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18, marginTop: 4 },
  iconButton: { width: 40, height: 40, borderRadius: 20, alignItems: 'center', justifyContent: 'center', backgroundColor: '#FFFFFF' },
  card: { padding: 16, marginTop: 13, borderRadius: 14, backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: colors.line },
  noticeCard: { padding: 16, marginTop: 13, borderRadius: 14, backgroundColor: '#FFF8E9', borderWidth: 1, borderColor: '#F0D8A5' },
  cardTitle: { color: colors.text, fontSize: 15, fontWeight: '800' },
  sectionTitle: { color: colors.text, fontSize: 18, fontWeight: '900' },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 12 },
  toggle: { minHeight: 39, justifyContent: 'center', paddingHorizontal: 13, borderRadius: 9, backgroundColor: '#E8ECE9' },
  toggleOnline: { backgroundColor: colors.green },
  toggleText: { color: colors.text, fontSize: 10, fontWeight: '900' },
  toggleTextOnline: { color: '#FFFFFF' },
  earningsRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 9 },
  earningsAmount: { color: colors.green, fontSize: 21, fontWeight: '900' },
  status: { alignSelf: 'flex-start', color: colors.green, fontSize: 12, fontWeight: '800', textTransform: 'capitalize', marginTop: 7, marginBottom: 12 },
  routeLabel: { color: colors.muted, fontSize: 9, fontWeight: '900', letterSpacing: 0.8, marginTop: 10 },
  routeValue: { color: colors.text, fontSize: 14, fontWeight: '700', marginTop: 3 },
  rideItem: { borderTopWidth: 1, borderTopColor: colors.line, marginTop: 14, paddingTop: 4 },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: 9, marginTop: 12 },
  primaryButton: { minHeight: 41, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 14, borderRadius: 9, backgroundColor: colors.green },
  primaryButtonText: { color: '#FFFFFF', fontSize: 11, fontWeight: '800', textTransform: 'capitalize' },
  secondaryButton: { minHeight: 41, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 14, borderRadius: 9, borderWidth: 1, borderColor: colors.line },
  secondaryButtonText: { color: colors.text, fontSize: 11, fontWeight: '800' },
  disabled: { opacity: 0.55 },
  error: { color: colors.red, fontSize: 12, lineHeight: 18, marginTop: 12 },
});
