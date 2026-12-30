import { MaterialCommunityIcons } from '@expo/vector-icons';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { LinearGradient } from 'expo-linear-gradient';
import * as Location from 'expo-location';
import { useRouter } from 'expo-router';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Image,
  Linking,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
  useWindowDimensions,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { vehicleForPassengerCount } from '../../../domain/ride-rules';
import { API_BASE_URL } from '../../../api/config';
import { searchPlaces, type PlaceSearchResult } from '../../../api/places';
import {
  cancelRide,
  getAssignedDriver,
  getRide,
  getRideLocation,
  requestRide,
  type AssignedDriver,
  type PassengerRide,
  type RideCoordinates,
} from '../../../api/rides';
import { connectRideUpdates } from '../../../api/realtime';
import RideMap from '../../../components/RideMap';

const bookingConfigured = Boolean(API_BASE_URL);

const destinations = [
  'Triveni Ghat',
  'Laxman Jhula',
  'Beatles Ashram',
  'Ram Jhula',
  'Parmarth Niketan',
  'Neer Garh Waterfall',
  'Gita Bhawan',
  'Shivpuri',
];

const activeRideStatuses = new Set([
  'searching',
  'accepted',
  'in_progress',
]);

function coordinatesFrom(value: unknown): RideCoordinates | null {
  if (!value || typeof value !== 'object' || !('latitude' in value) || !('longitude' in value)) {
    return null;
  }
  const { latitude, longitude } = value;
  return typeof latitude === 'number' && typeof longitude === 'number'
    && latitude >= -90 && latitude <= 90 && longitude >= -180 && longitude <= 180
    ? { latitude, longitude }
    : null;
}

function formatInr(amount: number): string {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(amount);
}

async function locationNameForCoordinates(coords: Location.LocationObjectCoords) {
  const [address] = await Location.reverseGeocodeAsync(coords);
  return address
    ? [address.name, address.street, address.district, address.city]
        .filter((part, index, parts) => part && parts.indexOf(part) === index)
        .join(', ')
    : '';
}

export default function PassengerDashboard() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const desktop = width >= 900;
  const [pickup, setPickup] = useState('');
  const [destination, setDestination] = useState('');
  const [riderMobile, setRiderMobile] = useState('');
  const [authReady, setAuthReady] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [pickupCoordinates, setPickupCoordinates] = useState<RideCoordinates | null>(null);
  const [destinationCoordinates, setDestinationCoordinates] = useState<RideCoordinates | null>(null);
  const [placeSearchTarget, setPlaceSearchTarget] = useState<'pickup' | 'destination' | null>(null);
  const [placeResults, setPlaceResults] = useState<PlaceSearchResult[]>([]);
  const [placeSearchBusy, setPlaceSearchBusy] = useState(false);
  const [placeSearchError, setPlaceSearchError] = useState('');
  const [passengerCount, setPassengerCount] = useState(1);
  const [locationLoading, setLocationLoading] = useState(false);
  const [locationTracking, setLocationTracking] = useState(false);
  const [locationMessage, setLocationMessage] = useState('');
  const [bookingMessage, setBookingMessage] = useState('');
  const [bookingSubmitting, setBookingSubmitting] = useState(false);
  const [bookingSucceeded, setBookingSucceeded] = useState(false);
  const [activeRideId, setActiveRideId] = useState('');
  const [activeRide, setActiveRide] = useState<PassengerRide | null>(null);
  const [assignedDriver, setAssignedDriver] = useState<AssignedDriver | null>(null);
  const [driverLocation, setDriverLocation] = useState<RideCoordinates | null>(null);
  const [passengerLocation, setPassengerLocation] = useState<RideCoordinates | null>(null);
  const [shareLiveLocation, setShareLiveLocation] = useState(false);
  const [rideNotice, setRideNotice] = useState('');
  const [rideActionBusy, setRideActionBusy] = useState(false);
  const locationSubscription = useRef<Location.LocationSubscription | null>(null);
  const locationRequestId = useRef(0);
  const placeSearchRequestId = useRef(0);

  const vehicle = useMemo(() => vehicleForPassengerCount(passengerCount), [passengerCount]);

  useEffect(() => () => {
    locationRequestId.current += 1;
    locationSubscription.current?.remove();
    locationSubscription.current = null;
  }, []);

  useEffect(() => {
    let active = true;
    AsyncStorage.multiGet(['isLoggedIn', 'userRole', 'userMobile'])
      .then((entries) => {
        if (!active) return;
        const values = Object.fromEntries(entries);
        if (values.isLoggedIn !== 'true' || values.userRole !== 'passenger') {
          router.replace({ pathname: '/login', params: { role: 'passenger', flow: 'booking' } });
          return;
        }
        setRiderMobile(values.userMobile ?? '');
        setAuthReady(true);
      })
      .catch(() => {
        if (active) {
          setBookingMessage('Could not verify your saved sign-in. Please sign in again.');
          router.replace({ pathname: '/login', params: { role: 'passenger', flow: 'booking' } });
        }
      });

    return () => {
      active = false;
    };
  }, [router]);

  useEffect(() => {
    if (!authReady) return;
    let active = true;
    AsyncStorage.getItem('activeRideId')
      .then((rideId) => {
        if (active && rideId) setActiveRideId(rideId);
      })
      .catch(() => {
        if (active) setRideNotice('Could not restore your active ride.');
      });
    return () => {
      active = false;
    };
  }, [authReady]);

  useEffect(() => {
    if (!activeRideId) return;
    let active = true;
    let timer: ReturnType<typeof setInterval> | undefined;

    const refreshRide = async (token: string) => {
      const ride = await getRide(token, activeRideId);
      if (!active) return;
      setActiveRide(ride);
      if (!ride.driver_id || ride.ride_status === 'cancelled') {
        setAssignedDriver(null);
        setDriverLocation(null);
        return;
      }

      const driver = await getAssignedDriver(token, activeRideId);
      if (active) setAssignedDriver(driver);
      if (activeRideStatuses.has(ride.ride_status)) {
        const location = await getRideLocation(token, activeRideId);
        if (active) setDriverLocation(location.driver_location);
      } else {
        setDriverLocation(null);
      }
    };

    void AsyncStorage.getItem('authToken')
      .then((token) => {
        if (!active || !token) return;
        const refresh = () => {
          void refreshRide(token).catch((error: unknown) => {
            if (active) setRideNotice(error instanceof Error ? error.message : 'Could not refresh ride status.');
          });
        };
        refresh();
        timer = setInterval(refresh, 6000);
      })
      .catch((error: unknown) => {
        if (active) setRideNotice(error instanceof Error ? error.message : 'Could not load ride updates.');
      });

    return () => {
      active = false;
      if (timer) clearInterval(timer);
    };
  }, [activeRideId]);

  const hasActiveRide = Boolean(activeRide && activeRideStatuses.has(activeRide.ride_status));

  useEffect(() => {
    if (activeRide && ['completed', 'cancelled', 'no_driver_found'].includes(activeRide.ride_status)) {
      setShareLiveLocation(false);
    }
  }, [activeRide?.ride_status]);

  useEffect(() => {
    if (!activeRideId || !hasActiveRide) return;
    let active = true;
    let socket: WebSocket | null = null;
    let passengerLocationSubscription: Location.LocationSubscription | null = null;
    let rideLocationRequestId = 0;

    const sendPassengerLocation = (coords: Location.LocationObjectCoords, connectedSocket: WebSocket) => {
      if (connectedSocket.readyState !== WebSocket.OPEN) return;
      const location = { latitude: coords.latitude, longitude: coords.longitude };
      setPassengerLocation(location);
      connectedSocket.send(JSON.stringify({ type: 'passenger:location:update', location }));
    };

    const startPassengerLocation = async (connectedSocket: WebSocket) => {
      if (!shareLiveLocation) return;
      const requestId = ++rideLocationRequestId;
      passengerLocationSubscription?.remove();
      passengerLocationSubscription = null;
      try {
        const permission = await Location.requestForegroundPermissionsAsync();
        if (!active || requestId !== rideLocationRequestId) return;
        if (!permission.granted) {
          setRideNotice('Location permission was denied. Turn on live sharing to show your location to the driver.');
          return;
        }
        const current = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
        if (!active || requestId !== rideLocationRequestId) return;
        sendPassengerLocation(current.coords, connectedSocket);
        const subscription = await Location.watchPositionAsync(
          { accuracy: Location.Accuracy.Balanced, timeInterval: 5000, distanceInterval: 10 },
          (update) => {
            if (active && requestId === rideLocationRequestId) {
              sendPassengerLocation(update.coords, connectedSocket);
            }
          },
        );
        if (!active || requestId !== rideLocationRequestId) {
          subscription.remove();
          return;
        }
        passengerLocationSubscription = subscription;
      } catch {
        if (active && requestId === rideLocationRequestId) {
          setRideNotice('Could not share your live location. Check your device permission and try again.');
        }
      }
    };

    void AsyncStorage.getItem('authToken')
      .then((token) => {
        if (!active || !token) return;
        socket = connectRideUpdates(token, activeRideId, (event, connectedSocket) => {
          if (event.type === 'authenticated') {
            connectedSocket.send(JSON.stringify({ type: 'ride:location:subscribe' }));
            void startPassengerLocation(connectedSocket);
          }
          if (event.type === 'ride:location:updated') {
            const location = coordinatesFrom(event.location);
            if (event.role === 'driver') setDriverLocation(location);
            if (event.role === 'passenger') setPassengerLocation(location);
          }
          if (event.type === 'ride:accepted') {
            setActiveRide((current) => current ? { ...current, ride_status: 'accepted' } : current);
            void getAssignedDriver(token, activeRideId).then(setAssignedDriver).catch((error: unknown) => {
              if (active) setRideNotice(error instanceof Error ? error.message : 'Could not load the assigned driver.');
            });
          }
          const rideStatus = event.ride_status;
          if (typeof rideStatus === 'string') {
            setActiveRide((current) => current ? { ...current, ride_status: rideStatus } : current);
          }
          if (event.type === 'ride:cancelled') {
            setActiveRide((current) => current ? { ...current, ride_status: 'cancelled' } : current);
          }
          if (event.type === 'ride:completed' && typeof event.finalFare === 'number') {
            setActiveRide((current) => current ? {
              ...current,
              ride_status: 'completed',
              finalFare: event.finalFare as number,
              paymentStatus: 'collect_externally',
            } : current);
          }
          if (event.type === 'ride:no_driver_found') {
            setActiveRide((current) => current ? { ...current, ride_status: 'no_driver_found' } : current);
          }
        }, (error) => {
          if (active) setRideNotice(error.message);
        });
      })
      .catch((error: unknown) => {
        if (active) setRideNotice(error instanceof Error ? error.message : 'Could not connect to ride updates.');
      });

    return () => {
      active = false;
      rideLocationRequestId += 1;
      passengerLocationSubscription?.remove();
      if (shareLiveLocation && socket?.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: 'passenger:location:stop' }));
      }
      socket?.close();
      setPassengerLocation(null);
    };
  }, [activeRideId, hasActiveRide, shareLiveLocation]);

  const handleLogout = async () => {
    try {
      await AsyncStorage.multiRemove(['isLoggedIn', 'userRole', 'userMobile', 'authToken', 'refreshToken']);
      router.replace('/landing');
    } catch {
      setBookingMessage('Could not safely sign out. Please try again.');
    }
  };

  const searchAddress = async (target: 'pickup' | 'destination', queryOverride?: string) => {
    if (placeSearchBusy) return;
    const query = queryOverride ?? (target === 'pickup' ? pickup : destination);
    if (!query.trim()) {
      setPlaceSearchTarget(target);
      setPlaceResults([]);
      setPlaceSearchError('Enter a place name or address to search.');
      return;
    }

    setPlaceSearchTarget(target);
    setPlaceResults([]);
    setPlaceSearchBusy(true);
    setPlaceSearchError('');
    const requestId = ++placeSearchRequestId.current;
    try {
      const results = await searchPlaces(query, pickupCoordinates);
      if (placeSearchRequestId.current !== requestId) return;
      setPlaceResults(results);
      if (results.length === 0) setPlaceSearchError('No matching places found. Try another name or enter the address.');
    } catch (error) {
      if (placeSearchRequestId.current === requestId) {
        setPlaceSearchError(error instanceof Error ? error.message : 'Place search could not be completed.');
      }
    } finally {
      if (placeSearchRequestId.current === requestId) setPlaceSearchBusy(false);
    }
  };

  const selectPlace = (place: PlaceSearchResult) => {
    placeSearchRequestId.current += 1;
    setPlaceSearchBusy(false);
    if (placeSearchTarget === 'pickup') {
      locationRequestId.current += 1;
      locationSubscription.current?.remove();
      locationSubscription.current = null;
      setLocationTracking(false);
      setLocationLoading(false);
      setPickup(place.label);
      setPickupCoordinates(place.coordinates);
    } else if (placeSearchTarget === 'destination') {
      setDestination(place.label);
      setDestinationCoordinates(place.coordinates);
    }
    setPlaceResults([]);
    setPlaceSearchTarget(null);
    setPlaceSearchError('');
    setBookingMessage('');
  };

  const toggleLiveLocation = async () => {
    if (locationSubscription.current) {
      locationRequestId.current += 1;
      locationSubscription.current.remove();
      locationSubscription.current = null;
      setLocationTracking(false);
      setLocationMessage('Live location paused. Your last pickup point remains selected.');
      return;
    }

    const requestId = ++locationRequestId.current;
    setLocationLoading(true);
    setLocationMessage('');
    try {
      const permission = await Location.requestForegroundPermissionsAsync();
      if (locationRequestId.current !== requestId) return;
      if (!permission.granted) {
        setLocationMessage('Location permission was denied. Enter a pickup point manually to continue.');
        setPickupCoordinates(null);
        return;
      }

      const current = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
      if (locationRequestId.current !== requestId) return;
      setPickupCoordinates(current.coords);
      try {
        const name = await locationNameForCoordinates(current.coords);
        if (locationRequestId.current === requestId && name) setPickup(name);
      } catch {
        if (locationRequestId.current === requestId) {
          setLocationMessage('Live location is available, but its place name could not be determined.');
        }
      }

      const subscription = await Location.watchPositionAsync(
        {
          accuracy: Location.Accuracy.Balanced,
          timeInterval: 5000,
          distanceInterval: 10,
        },
        (update) => {
          if (locationRequestId.current !== requestId) return;
          setPickupCoordinates(update.coords);
          void locationNameForCoordinates(update.coords)
            .then((name) => {
              if (locationRequestId.current === requestId && name) setPickup(name);
            })
            .catch(() => {
              if (locationRequestId.current === requestId) {
                setLocationMessage('Live location is on, but the pickup place name could not be refreshed.');
              }
            });
        },
      );
      if (locationRequestId.current !== requestId) {
        subscription.remove();
        return;
      }
      locationSubscription.current = subscription;
      setLocationTracking(true);
      setLocationMessage('Live location is on. Your pickup updates as you move.');
    } catch {
      if (locationRequestId.current !== requestId) return;
      locationSubscription.current?.remove();
      locationSubscription.current = null;
      setLocationTracking(false);
      setLocationMessage('Could not start live location. Check your device permission and try again.');
    } finally {
      if (locationRequestId.current === requestId) setLocationLoading(false);
    }
  };

  const submitBooking = async () => {
    if (bookingSubmitting) return;
    setBookingSucceeded(false);
    if (!pickup.trim()) {
      setBookingMessage('Enter or select a pickup point before requesting a ride.');
      return;
    }
    if (!destination.trim()) {
      setBookingMessage('Choose or enter your destination.');
      return;
    }
    if (!pickupCoordinates) {
      setBookingMessage('Set your pickup with “Use my current location” so nearby drivers can find your request.');
      return;
    }
    if (!destinationCoordinates) {
      setBookingMessage('Select a destination from place search so the service area can be verified.');
      return;
    }
    setBookingSubmitting(true);
    setBookingMessage('');
    try {
      const token = await AsyncStorage.getItem('authToken');
      if (!token) {
        throw new Error('Your sign-in has expired. Please sign in again before requesting a ride.');
      }
      const ride = await requestRide(token, {
        pickup: {
          label: pickup.trim(),
          ...(pickupCoordinates
            ? {
                coordinates: {
                  latitude: pickupCoordinates.latitude,
                  longitude: pickupCoordinates.longitude,
                },
              }
            : {}),
        },
        destination: {
          label: destination.trim(),
          ...(destinationCoordinates ? { coordinates: destinationCoordinates } : {}),
        },
        passengerCount,
      });
      locationRequestId.current += 1;
      locationSubscription.current?.remove();
      locationSubscription.current = null;
      setLocationTracking(false);
      await AsyncStorage.setItem('activeRideId', ride._id);
      setActiveRide(null);
      setAssignedDriver(null);
      setDriverLocation(null);
      setPassengerLocation(null);
      setRideNotice('');
      setActiveRideId(ride._id);
      setBookingMessage(`Ride request sent. Waiting for a driver to accept (request ${ride._id}).`);
      setBookingSucceeded(true);
    } catch (error) {
      setBookingMessage(error instanceof Error ? error.message : 'The ride request could not be sent.');
    } finally {
      setBookingSubmitting(false);
    }
  };

  const handleCancelRide = async () => {
    if (!activeRideId || rideActionBusy) return;
    setRideActionBusy(true);
    setRideNotice('');
    try {
      const token = await AsyncStorage.getItem('authToken');
      if (!token) throw new Error('Your sign-in has expired. Please sign in again.');
      const ride = await cancelRide(token, activeRideId);
      setActiveRide(ride);
      setAssignedDriver(null);
      setDriverLocation(null);
      setPassengerLocation(null);
    } catch (error) {
      setRideNotice(error instanceof Error ? error.message : 'Could not cancel this ride.');
    } finally {
      setRideActionBusy(false);
    }
  };

  const dismissRide = async () => {
    try {
      await AsyncStorage.removeItem('activeRideId');
      setActiveRideId('');
      setActiveRide(null);
      setAssignedDriver(null);
      setDriverLocation(null);
      setPassengerLocation(null);
      setRideNotice('');
    } catch {
      setRideNotice('Could not clear the completed ride from this device.');
    }
  };

  const openRideDirections = async () => {
    if (!activeRide) return;
    const origin = activeRide.pickup_coordinates
      ? `${activeRide.pickup_coordinates.latitude},${activeRide.pickup_coordinates.longitude}`
      : activeRide.pickup_location;
    const target = activeRide.destination_coordinates
      ? `${activeRide.destination_coordinates.latitude},${activeRide.destination_coordinates.longitude}`
      : activeRide.destination;
    try {
      await Linking.openURL(
        `https://www.google.com/maps/dir/?api=1&origin=${encodeURIComponent(origin)}&destination=${encodeURIComponent(target)}&travelmode=driving`,
      );
    } catch {
      setRideNotice('Could not open a maps app for this ride.');
    }
  };

  if (!authReady) {
    return (
      <View style={[styles.container, styles.loadingScreen, { paddingTop: insets.top }]}>
        <MaterialCommunityIcons name="rickshaw" size={35} color={colors.green} />
        <Text style={styles.loadingText}>Checking your passenger account…</Text>
      </View>
    );
  }

  return (
    <View style={[styles.container, { paddingTop: insets.top }]}>
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={[styles.scroll, styles.contentWidth]}>
        <View style={styles.header}>
          <View style={styles.brand}>
            <View style={styles.logoMark}>
              <MaterialCommunityIcons name="rickshaw" size={24} color={colors.green} />
            </View>
            <View>
              <Text style={styles.brandName}>RishiRide</Text>
              <Text style={styles.brandLocation}>Ride Local. Go Far.</Text>
            </View>
          </View>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={profileOpen ? 'Close profile menu' : 'Open profile menu'}
            accessibilityState={{ expanded: profileOpen }}
            style={styles.profileButton}
            onPress={() => setProfileOpen((open) => !open)}
          >
            <MaterialCommunityIcons name="account-outline" size={22} color={colors.text} />
          </Pressable>
        </View>

        {profileOpen && (
          <View style={styles.profileMenu}>
            <View style={styles.profileSummary}>
              <View style={styles.profileAvatar}>
                <MaterialCommunityIcons name="account" size={20} color={colors.green} />
              </View>
              <View style={styles.profileDetails}>
                <Text style={styles.profileName}>Passenger account</Text>
                <Text style={styles.profileMobile}>{riderMobile}</Text>
              </View>
            </View>
            <Pressable accessibilityRole="button" style={styles.logoutButton} onPress={handleLogout}>
              <MaterialCommunityIcons name="logout" size={17} color="#B7463C" />
              <Text style={styles.logoutText}>Sign out</Text>
            </Pressable>
          </View>
        )}

        <View style={[styles.heroSection, desktop && styles.heroSectionDesktop]}>
          <View style={[styles.heroCopy, desktop && styles.heroCopyDesktop]}>
            <View style={styles.eyebrowRow}>
              <View style={styles.liveDot} />
              <Text style={styles.eyebrow}>LOCAL RIDES, MADE SIMPLE</Text>
            </View>
            <Text style={styles.title}>Good Morning,</Text>
            <Text style={styles.greetingName}>Rider!</Text>
            <Text style={styles.subtitle}>Where would you like to go today?</Text>

            <View style={styles.bookingPanel}>
          <View style={styles.fieldRow}>
            <View style={styles.routeDots}>
              <View style={styles.pickupDot} />
              <View style={styles.routeLine} />
              <View style={styles.destinationDot} />
            </View>
            <View style={styles.fields}>
              <Text style={styles.label}>PICKUP</Text>
              <View style={styles.searchRow}>
                <TextInput
                  accessibilityLabel="Pickup location"
                  style={[styles.input, styles.searchInput]}
                  value={pickup}
                  onChangeText={(value) => {
                    placeSearchRequestId.current += 1;
                    setPlaceSearchBusy(false);
                    locationRequestId.current += 1;
                    locationSubscription.current?.remove();
                    locationSubscription.current = null;
                    setLocationTracking(false);
                    setLocationLoading(false);
                    setPickup(value);
                    setPickupCoordinates(null);
                    setPlaceResults([]);
                    setPlaceSearchTarget(null);
                    setPlaceSearchError('');
                    setLocationMessage('');
                    setBookingMessage('');
                  }}
                  onSubmitEditing={() => void searchAddress('pickup')}
                  placeholder="Enter a pickup point"
                  placeholderTextColor={colors.muted}
                  returnKeyType="search"
                />
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="Search pickup places"
                  style={[styles.searchButton, placeSearchBusy && styles.disabled]}
                  onPress={() => void searchAddress('pickup')}
                  disabled={placeSearchBusy}
                >
                  <MaterialCommunityIcons name="magnify" size={19} color={colors.green} />
                </Pressable>
              </View>
              <View style={styles.fieldDivider} />
              <Text style={styles.label}>DESTINATION</Text>
              <View style={styles.searchRow}>
                <TextInput
                  accessibilityLabel="Destination"
                  style={[styles.input, styles.searchInput]}
                  value={destination}
                  onChangeText={(value) => {
                    placeSearchRequestId.current += 1;
                    setPlaceSearchBusy(false);
                    setDestination(value);
                    setDestinationCoordinates(null);
                    setPlaceResults([]);
                    setPlaceSearchTarget(null);
                    setPlaceSearchError('');
                    setBookingMessage('');
                  }}
                  onSubmitEditing={() => void searchAddress('destination')}
                  placeholder="Where are you headed?"
                  placeholderTextColor={colors.muted}
                  returnKeyType="search"
                />
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="Search destination places"
                  style={[styles.searchButton, placeSearchBusy && styles.disabled]}
                  onPress={() => void searchAddress('destination')}
                  disabled={placeSearchBusy}
                >
                  <MaterialCommunityIcons name="magnify" size={19} color={colors.green} />
                </Pressable>
              </View>
              {!destinationCoordinates && (
                <Text accessibilityLiveRegion="polite" style={styles.placeSearchHint}>
                  Search and select a destination within Rishikesh to set its map coordinates.
                </Text>
              )}
              {(placeSearchTarget || placeSearchBusy || placeSearchError) && (
                <View style={styles.placeSearchResults}>
                  <Text style={styles.placeSearchTitle}>
                    {placeSearchTarget === 'pickup' ? 'Pickup places' : 'Destination places'}
                  </Text>
                  {placeSearchBusy && <Text style={styles.placeSearchHint}>Searching nearby places…</Text>}
                  {placeResults.map((place) => (
                    <Pressable
                      key={place.id}
                      accessibilityRole="button"
                      accessibilityLabel={`Use ${place.label}`}
                      style={styles.placeResult}
                      onPress={() => selectPlace(place)}
                    >
                      <MaterialCommunityIcons name="map-marker-outline" size={17} color={colors.green} />
                      <Text style={styles.placeResultText}>{place.label}</Text>
                    </Pressable>
                  ))}
                  {!!placeSearchError && <Text accessibilityRole="alert" style={styles.placeSearchError}>{placeSearchError}</Text>}
                </View>
              )}
            </View>
          </View>

          <Pressable
            accessibilityRole="button"
            accessibilityLabel={locationTracking ? 'Stop live location' : 'Use current location'}
            accessibilityState={{ busy: locationLoading }}
            style={[styles.gpsButton, locationLoading && styles.disabled]}
            onPress={toggleLiveLocation}
            disabled={locationLoading}
          >
            <MaterialCommunityIcons name="crosshairs-gps" size={19} color={colors.green} />
            <Text style={styles.gpsText}>
              {locationLoading
                ? 'Finding your location…'
                : locationTracking
                  ? 'Stop live location'
                  : 'Use my current location'}
            </Text>
          </Pressable>
          {!!locationMessage && <Text accessibilityLiveRegion="polite" style={styles.noticeText}>{locationMessage}</Text>}

          <View style={styles.locationSharingRow}>
            <View style={styles.locationSharingCopy}>
              <Text style={styles.locationSharingTitle}>Share my live location</Text>
              <Text style={styles.locationSharingHint}>Visible to your assigned driver during the ride</Text>
            </View>
            <Switch
              accessibilityLabel="Share live location with assigned driver"
              value={shareLiveLocation}
              onValueChange={setShareLiveLocation}
              trackColor={{ false: '#CED8D2', true: '#8DD4AE' }}
              thumbColor={shareLiveLocation ? colors.green : '#F6F7F6'}
            />
          </View>

          <View style={styles.passengerBar}>
            <View>
              <Text style={styles.label}>PASSENGERS</Text>
              <Text style={styles.passengerHint}>Choose the group size</Text>
            </View>
            <View style={styles.stepper}>
              <Pressable accessibilityRole="button" accessibilityLabel="Remove one passenger" style={styles.stepButton} onPress={() => setPassengerCount((count) => Math.max(1, count - 1))}>
                <MaterialCommunityIcons name="minus" size={18} color={colors.text} />
              </Pressable>
              <Text style={styles.count}>{passengerCount}</Text>
              <Pressable accessibilityRole="button" accessibilityLabel="Add one passenger" style={styles.stepButton} onPress={() => setPassengerCount((count) => Math.min(6, count + 1))}>
                <MaterialCommunityIcons name="plus" size={18} color={colors.text} />
              </Pressable>
            </View>
          </View>

          <View style={styles.vehicleStrip}>
            <MaterialCommunityIcons name="rickshaw" size={20} color={colors.green} />
            <Text style={styles.vehicleText}>{vehicle}</Text>
            <Text style={styles.capacityText}>{passengerCount <= 3 ? 'UP TO 3' : '4+ PASSENGERS'}</Text>
          </View>

          <Pressable
            accessibilityRole="button"
            accessibilityState={{
              busy: bookingSubmitting,
              disabled: bookingSubmitting || !pickupCoordinates || !destinationCoordinates,
            }}
            style={[
              styles.bookButton,
              (bookingSubmitting || !pickupCoordinates || !destinationCoordinates) && styles.disabled,
            ]}
            onPress={submitBooking}
            disabled={bookingSubmitting || !pickupCoordinates || !destinationCoordinates}
          >
            <Text style={styles.bookButtonText}>{bookingSubmitting ? 'Sending request…' : 'Book Ride'}</Text>
            <MaterialCommunityIcons name="arrow-right" size={20} color="#FFFFFF" />
          </Pressable>
          {!!bookingMessage && <Text accessibilityRole="alert" style={bookingSucceeded ? styles.bookingSuccess : styles.bookingError}>{bookingMessage}</Text>}
            </View>
          </View>

          <View style={[styles.heroArtwork, !desktop && styles.heroArtworkMobile]}>
            <LinearGradient
              colors={['#DCEFFC', '#EAF8F0', '#F6F5E9']}
              style={StyleSheet.absoluteFill}
            />
            <View style={styles.artSun} />
            <View style={styles.artMountainBack} />
            <View style={styles.artMountainFront} />
            <View style={styles.artRiver} />
            <View style={styles.artRoad} />
            <Text style={styles.artCaption}>Rishikesh{'\n'}Awaits!</Text>
            <MaterialCommunityIcons name="rickshaw" size={desktop ? 190 : 155} color={colors.green} style={styles.artRickshaw} />
          </View>
        </View>

        <View style={styles.serviceNote}>
          <MaterialCommunityIcons name="information-outline" size={19} color={colors.green} />
          <Text style={styles.serviceNoteText}>
            {bookingConfigured
              ? 'Your ride request is sent to the driver queue after you book.'
              : 'Ride requests are unavailable until the API URL is configured.'}
          </Text>
        </View>

        {activeRideId && (
          <View style={styles.rideTrackingPanel}>
            <View style={styles.rideTrackingHeader}>
              <View>
                <Text style={styles.sectionKicker}>LIVE RIDE</Text>
                <Text style={styles.sectionTitle}>
                  {activeRide ? activeRide.ride_status.replace(/_/g, ' ') : 'Connecting…'}
                </Text>
              </View>
              {activeRide && ['searching', 'requested', 'accepted', 'driver_arriving', 'driver_arrived'].includes(activeRide.ride_status) && (
                <Pressable
                  accessibilityRole="button"
                  style={[styles.cancelRideButton, rideActionBusy && styles.disabled]}
                  onPress={() => void handleCancelRide()}
                  disabled={rideActionBusy}
                >
                  <Text style={styles.cancelRideText}>{rideActionBusy ? 'Please wait…' : 'Cancel ride'}</Text>
                </Pressable>
              )}
            </View>
            {activeRide && (
              <>
                <Text style={styles.rideRouteText}>
                  {activeRide.pickup_location} → {activeRide.destination}
                </Text>
                {typeof activeRide.estimatedFare === 'number'
                  || typeof activeRide.estimated_fare === 'number'
                  || typeof activeRide.fare_estimate === 'number' ? (
                    <Text style={styles.locationNotice}>
                      Estimated fare: {formatInr(
                        activeRide.estimatedFare
                          ?? activeRide.estimated_fare
                          ?? activeRide.fare_estimate
                          ?? 0,
                      )}
                      {typeof (activeRide.distanceKm ?? activeRide.distance_km) === 'number'
                        ? ` · ${((activeRide.distanceKm ?? activeRide.distance_km) as number).toFixed(1)} km`
                        : ''}
                    </Text>
                  ) : null}
                {activeRide.ride_status === 'completed' && (
                  <Text style={styles.rideRouteText}>
                    {typeof (activeRide.finalFare ?? activeRide.final_fare) === 'number'
                      ? `Pay ${formatInr((activeRide.finalFare ?? activeRide.final_fare) as number)} directly to driver (Cash / UPI).`
                      : 'Payment is collected directly by the driver (Cash / UPI).'}
                  </Text>
                )}
                <RideMap
                  pickup={activeRide.pickup_coordinates
                    ? { ...activeRide.pickup_coordinates, label: `Pickup: ${activeRide.pickup_location}` }
                    : null}
                  destination={activeRide.destination_coordinates
                    ? { ...activeRide.destination_coordinates, label: `Destination: ${activeRide.destination}` }
                    : null}
                  driver={driverLocation ? { ...driverLocation, label: 'Driver' } : null}
                  passenger={shareLiveLocation && passengerLocation
                    ? { ...passengerLocation, label: 'Your live location' }
                    : null}
                />
                <Pressable
                  accessibilityRole="button"
                  style={styles.directionsButton}
                  onPress={() => void openRideDirections()}
                >
                  <MaterialCommunityIcons name="directions" size={18} color={colors.green} />
                  <Text style={styles.directionsText}>Open route in Google Maps</Text>
                </Pressable>
                {assignedDriver && (
                  <View style={styles.assignedDriver}>
                    {assignedDriver.profile_photo_url ? (
                      <Image source={{ uri: assignedDriver.profile_photo_url }} style={styles.driverPhoto} />
                    ) : (
                      <View style={styles.driverPhotoPlaceholder}>
                        <MaterialCommunityIcons name="account" size={20} color={colors.green} />
                      </View>
                    )}
                    <View style={styles.assignedDriverDetails}>
                      <Text style={styles.driverName}>{assignedDriver.name || 'Assigned driver'}</Text>
                      {!!assignedDriver.vehicle_type && (
                        <Text style={styles.assignedDriverMeta}>{assignedDriver.vehicle_type}</Text>
                      )}
                      {!!assignedDriver.vehicle_number && (
                        <Text style={styles.assignedDriverMeta}>{assignedDriver.vehicle_number}</Text>
                      )}
                      {!!assignedDriver.phone && (
                        <Text style={styles.assignedDriverMeta}>{assignedDriver.phone}</Text>
                      )}
                      {typeof assignedDriver.rating === 'number' && (
                        <Text style={styles.assignedDriverMeta}>Rating: {assignedDriver.rating}</Text>
                      )}
                    </View>
                  </View>
                )}
                {driverLocation && (
                  <Text style={styles.locationNotice}>
                    Driver location: {driverLocation.latitude.toFixed(5)}, {driverLocation.longitude.toFixed(5)}
                  </Text>
                )}
                {activeRide.ride_status === 'no_driver_found' && (
                  <Text style={styles.bookingError}>No nearby driver accepted the request within five minutes. You can try booking again.</Text>
                )}
                {['completed', 'cancelled', 'no_driver_found'].includes(activeRide.ride_status) && (
                  <Pressable accessibilityRole="button" onPress={() => void dismissRide()} style={styles.dismissRideButton}>
                    <Text style={styles.dismissRideText}>Dismiss ride</Text>
                  </Pressable>
                )}
              </>
            )}
            {!!rideNotice && <Text accessibilityRole="alert" style={styles.bookingError}>{rideNotice}</Text>}
          </View>
        )}

        <View style={styles.sectionHeader}>
          <View>
            <Text style={styles.sectionKicker}>A FEW PLACES TO START</Text>
            <Text style={styles.sectionTitle}>Around Rishikesh</Text>
          </View>
          <MaterialCommunityIcons name="map-outline" size={22} color={colors.green} />
        </View>
        <View style={styles.destinationGrid}>
          {destinations.map((place, index) => (
            <Pressable
              key={place}
              accessibilityRole="button"
              style={styles.destination}
              onPress={() => {
                setDestination(place);
                setDestinationCoordinates(null);
                void searchAddress('destination', place);
              }}
            >
              <LinearGradient
                colors={destinationColors[index % destinationColors.length]}
                style={styles.destinationArt}
              >
                <MaterialCommunityIcons name={destinationIcons[index % destinationIcons.length]} size={28} color="#FFFFFF" />
                <Text style={styles.destinationNumber}>{String(index + 1).padStart(2, '0')}</Text>
              </LinearGradient>
              <View style={styles.destinationCaption}>
                <Text style={styles.destinationName}>{place}</Text>
                <MaterialCommunityIcons name="arrow-top-right" size={15} color={colors.green} />
              </View>
            </Pressable>
          ))}
        </View>

        <View style={styles.footer}>
          <Text style={styles.footerBrand}>Rishi<Text style={styles.footerAccent}>Ride</Text></Text>
          <View style={styles.footerLinks}>
            <Pressable accessibilityRole="button" onPress={() => router.push('/landing')}>
              <Text style={styles.footerLink}>Home</Text>
            </Pressable>
            <Pressable accessibilityRole="button" onPress={() => router.push('/about')}>
              <Text style={styles.footerLink}>About</Text>
            </Pressable>
            <Pressable accessibilityRole="button" onPress={() => router.push('/contact')}>
              <Text style={styles.footerLink}>Contact</Text>
            </Pressable>
          </View>
          <Text style={styles.footerCopyright}>© 2026 RishiRide · Rishikesh</Text>
        </View>
        {pickupCoordinates && (
          <Text style={styles.locationPrivacy}>
            Pickup coordinates are shared with nearby drivers. Live trip location is shared only when you turn it on.
          </Text>
        )}
      </ScrollView>
    </View>
  );
}

const destinationColors = [
  ['#82B9A6', '#1A7058'],
  ['#8BB5C5', '#357F91'],
  ['#A6B884', '#607A49'],
  ['#D7AE76', '#A66F3D'],
] as const;

const destinationIcons: (keyof typeof MaterialCommunityIcons.glyphMap)[] = [
  'temple-buddhist',
  'bridge',
  'water',
  'pine-tree',
];

const colors = {
  ink: '#15323A',
  background: '#FFFFFF',
  panel: '#FFFFFF',
  panelRaised: '#E8F5EB',
  line: '#E2ECE6',
  text: '#1C333B',
  muted: '#73858A',
  mint: '#C8F3D8',
  green: '#078653',
  amber: '#8B6B31',
};

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: colors.background },
  contentWidth: { width: '92%', maxWidth: 1160, alignSelf: 'center' },
  loadingScreen: { alignItems: 'center', justifyContent: 'center', gap: 12 },
  loadingText: { color: colors.muted, fontSize: 13 },
  scroll: { paddingBottom: 34 },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingVertical: 14 },
  brand: { flexDirection: 'row', alignItems: 'center', gap: 9 },
  logoMark: { width: 42, height: 42, borderRadius: 21, backgroundColor: '#E5F6E9', alignItems: 'center', justifyContent: 'center' },
  brandName: { color: colors.text, fontSize: 19, fontWeight: '900' },
  brandLocation: { color: colors.muted, fontSize: 9, fontWeight: '700', marginTop: 1 },
  profileButton: { width: 41, height: 41, borderWidth: 1, borderColor: colors.line, borderRadius: 21, alignItems: 'center', justifyContent: 'center', backgroundColor: '#FFFFFF' },
  profileMenu: { alignSelf: 'flex-end', width: 255, padding: 13, borderRadius: 13, borderWidth: 1, borderColor: colors.line, backgroundColor: '#FFFFFF', elevation: 5, shadowColor: '#173A2E', shadowOpacity: 0.1, shadowRadius: 12, shadowOffset: { width: 0, height: 5 }, zIndex: 2 },
  profileSummary: { flexDirection: 'row', alignItems: 'center', gap: 9, paddingBottom: 11 },
  profileAvatar: { width: 36, height: 36, borderRadius: 18, backgroundColor: '#E5F6E9', alignItems: 'center', justifyContent: 'center' },
  profileDetails: { flex: 1 },
  profileName: { color: colors.text, fontSize: 12, fontWeight: '800' },
  profileMobile: { color: colors.muted, fontSize: 10, marginTop: 3 },
  logoutButton: { flexDirection: 'row', alignItems: 'center', gap: 7, borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 10 },
  logoutText: { color: '#B7463C', fontSize: 11, fontWeight: '800' },
  heroSection: { gap: 20, paddingTop: 15, paddingBottom: 20 },
  heroSectionDesktop: { flexDirection: 'row', alignItems: 'center', minHeight: 440 },
  heroCopy: { width: '100%' },
  heroCopyDesktop: { width: '53%' },
  eyebrowRow: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 5 },
  liveDot: { width: 7, height: 7, borderRadius: 4, backgroundColor: colors.green },
  eyebrow: { color: colors.green, fontSize: 10, fontWeight: '900', letterSpacing: 1.1 },
  title: { color: colors.text, fontSize: 30, lineHeight: 35, fontWeight: '900', marginTop: 13 },
  greetingName: { color: colors.green, fontSize: 32, lineHeight: 37, fontWeight: '900' },
  subtitle: { color: colors.muted, fontSize: 13, marginTop: 4, marginBottom: 17 },
  bookingPanel: { backgroundColor: colors.panel, borderRadius: 14, borderWidth: 1, borderColor: colors.line, padding: 15, elevation: 4, shadowColor: '#193D30', shadowOpacity: 0.07, shadowRadius: 12, shadowOffset: { width: 0, height: 4 } },
  fieldRow: { flexDirection: 'row', gap: 12 },
  routeDots: { width: 14, alignItems: 'center', paddingTop: 26, paddingBottom: 19 },
  pickupDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.green },
  routeLine: { width: 1, flex: 1, minHeight: 31, backgroundColor: '#CBD8D0', marginVertical: 6 },
  destinationDot: { width: 10, height: 10, backgroundColor: '#D5A952' },
  fields: { flex: 1 },
  label: { color: colors.muted, fontSize: 9, fontWeight: '900', letterSpacing: 1 },
  input: { color: colors.text, fontSize: 14, fontWeight: '700', paddingVertical: 8, minHeight: 40 },
  searchRow: { flexDirection: 'row', alignItems: 'center', gap: 5 },
  searchInput: { flex: 1 },
  searchButton: { width: 36, height: 36, borderRadius: 8, alignItems: 'center', justifyContent: 'center', backgroundColor: '#E8F5EB' },
  placeSearchResults: { borderWidth: 1, borderColor: colors.line, borderRadius: 8, padding: 8, marginTop: 4, backgroundColor: '#FAFCFA' },
  placeSearchTitle: { color: colors.muted, fontSize: 9, fontWeight: '900', letterSpacing: 0.6, marginBottom: 3 },
  placeSearchHint: { color: colors.muted, fontSize: 10, paddingVertical: 5 },
  placeResult: { minHeight: 34, flexDirection: 'row', alignItems: 'center', gap: 7, borderTopWidth: 1, borderTopColor: colors.line, paddingVertical: 5 },
  placeResultText: { color: colors.text, fontSize: 10, fontWeight: '700', flex: 1 },
  placeSearchError: { color: '#A43D32', fontSize: 10, lineHeight: 14, paddingVertical: 4 },
  fieldDivider: { height: 1, backgroundColor: colors.line, marginVertical: 8 },
  gpsButton: { minHeight: 39, flexDirection: 'row', alignItems: 'center', gap: 8, borderTopWidth: 1, borderTopColor: colors.line, marginTop: 7, paddingTop: 10 },
  disabled: { opacity: 0.55 },
  gpsText: { color: colors.green, fontSize: 12, fontWeight: '800' },
  noticeText: { color: colors.amber, fontSize: 11, lineHeight: 16, marginTop: 6 },
  locationSharingRow: { flexDirection: 'row', alignItems: 'center', gap: 12, borderTopWidth: 1, borderTopColor: colors.line, marginTop: 10, paddingTop: 10 },
  locationSharingCopy: { flex: 1 },
  locationSharingTitle: { color: colors.text, fontSize: 11, fontWeight: '800' },
  locationSharingHint: { color: colors.muted, fontSize: 9, lineHeight: 13, marginTop: 3 },
  passengerBar: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', borderTopWidth: 1, borderTopColor: colors.line, marginTop: 11, paddingTop: 12 },
  passengerHint: { color: colors.text, fontSize: 12, fontWeight: '700', marginTop: 4 },
  stepper: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  stepButton: { width: 33, height: 33, borderRadius: 17, backgroundColor: colors.panelRaised, alignItems: 'center', justifyContent: 'center' },
  count: { color: colors.text, fontSize: 15, fontWeight: '900', minWidth: 17, textAlign: 'center' },
  vehicleStrip: { flexDirection: 'row', alignItems: 'center', gap: 8, backgroundColor: '#F3F8F4', borderRadius: 8, paddingHorizontal: 10, paddingVertical: 9, marginTop: 13 },
  vehicleText: { color: colors.text, fontSize: 12, fontWeight: '800', flex: 1 },
  capacityText: { color: colors.muted, fontSize: 9, fontWeight: '900' },
  bookButton: { height: 48, backgroundColor: colors.green, borderRadius: 9, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10, marginTop: 12 },
  bookButtonText: { color: '#FFFFFF', fontSize: 13, fontWeight: '900' },
  bookingError: { color: '#A43D32', fontSize: 11, lineHeight: 16, marginTop: 9 },
  bookingSuccess: { color: colors.green, fontSize: 11, lineHeight: 16, marginTop: 9 },
  heroArtwork: { width: '100%', height: 245, alignSelf: 'center', position: 'relative', overflow: 'hidden', borderRadius: 18, alignItems: 'center', justifyContent: 'center' },
  heroArtworkMobile: { height: 225 },
  artSun: { position: 'absolute', top: 26, right: 40, width: 44, height: 44, borderRadius: 22, backgroundColor: '#FFF0BA' },
  artMountainBack: { position: 'absolute', left: -20, right: -20, bottom: 50, height: 105, borderTopLeftRadius: 100, borderTopRightRadius: 100, backgroundColor: '#B7DCC8', transform: [{ scaleX: 1.15 }] },
  artMountainFront: { position: 'absolute', left: -30, right: -30, bottom: 35, height: 77, borderTopLeftRadius: 100, borderTopRightRadius: 100, backgroundColor: '#80BA91', transform: [{ scaleX: 1.1 }] },
  artRiver: { position: 'absolute', left: 0, right: 0, bottom: 0, height: 40, backgroundColor: '#83C8C3' },
  artRoad: { position: 'absolute', left: 0, right: 0, bottom: 0, height: 30, backgroundColor: '#536762' },
  artCaption: { position: 'absolute', left: 21, top: 24, color: '#17363B', fontSize: 17, lineHeight: 20, fontWeight: '900', fontStyle: 'italic', transform: [{ rotate: '-6deg' }] },
  artRickshaw: { position: 'absolute', bottom: 20, right: '22%' },
  serviceNote: { flexDirection: 'row', alignItems: 'flex-start', gap: 9, borderBottomWidth: 1, borderBottomColor: colors.line, paddingVertical: 13 },
  serviceNoteText: { color: colors.muted, fontSize: 11, lineHeight: 16, flex: 1 },
  rideTrackingPanel: { padding: 15, marginTop: 16, borderRadius: 13, borderWidth: 1, borderColor: colors.line, backgroundColor: '#FFFFFF' },
  rideTrackingHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10 },
  rideRouteText: { color: colors.text, fontSize: 12, fontWeight: '700', marginTop: 12 },
  directionsButton: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 7, minHeight: 38, borderRadius: 8, backgroundColor: '#E8F5EB', marginTop: 9 },
  directionsText: { color: colors.green, fontSize: 10, fontWeight: '800' },
  assignedDriver: { flexDirection: 'row', alignItems: 'center', gap: 10, borderTopWidth: 1, borderTopColor: colors.line, marginTop: 12, paddingTop: 12 },
  driverPhoto: { width: 44, height: 44, borderRadius: 22, backgroundColor: '#E5F6E9' },
  driverPhotoPlaceholder: { width: 44, height: 44, borderRadius: 22, backgroundColor: '#E5F6E9', alignItems: 'center', justifyContent: 'center' },
  assignedDriverDetails: { flex: 1, gap: 2 },
  driverName: { color: colors.text, fontSize: 13, fontWeight: '900' },
  assignedDriverMeta: { color: colors.muted, fontSize: 10 },
  locationNotice: { color: colors.green, fontSize: 10, fontWeight: '700', marginTop: 11 },
  cancelRideButton: { paddingHorizontal: 10, paddingVertical: 8, borderRadius: 8, backgroundColor: '#FFF0EE' },
  cancelRideText: { color: '#A43D32', fontSize: 10, fontWeight: '800' },
  dismissRideButton: { alignSelf: 'flex-start', paddingHorizontal: 10, paddingVertical: 8, marginTop: 10, borderRadius: 8, backgroundColor: '#E8F5EB' },
  dismissRideText: { color: colors.green, fontSize: 10, fontWeight: '800' },
  sectionHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-end', marginTop: 21, marginBottom: 12 },
  sectionKicker: { color: colors.green, fontSize: 9, fontWeight: '900', letterSpacing: 1 },
  sectionTitle: { color: colors.text, fontSize: 21, fontWeight: '900', marginTop: 4 },
  destinationGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 11 },
  destination: { width: '48%', minHeight: 120, flexGrow: 1, overflow: 'hidden', borderRadius: 12, backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: colors.line },
  destinationArt: { height: 83, alignItems: 'center', justifyContent: 'center', position: 'relative' },
  destinationNumber: { position: 'absolute', top: 7, left: 9, color: 'rgba(255,255,255,0.9)', fontSize: 9, fontWeight: '900' },
  destinationCaption: { minHeight: 35, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 5, paddingHorizontal: 9 },
  destinationName: { color: colors.text, fontSize: 11, fontWeight: '800', flex: 1 },
  footer: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12, borderTopWidth: 1, borderTopColor: colors.line, marginTop: 25, paddingTop: 16, paddingBottom: 7 },
  footerBrand: { color: colors.text, fontSize: 15, fontWeight: '900' },
  footerAccent: { color: colors.green },
  footerLinks: { flexDirection: 'row', gap: 16 },
  footerLink: { color: colors.muted, fontSize: 10, fontWeight: '700' },
  footerCopyright: { color: colors.muted, fontSize: 9 },
  locationPrivacy: { color: colors.muted, fontSize: 9, textAlign: 'center', marginTop: 8 },
});