export type RideMapPoint = {
  latitude: number;
  longitude: number;
  label: string;
};

export type RideMapProps = {
  pickup?: RideMapPoint | null;
  destination?: RideMapPoint | null;
  driver?: RideMapPoint | null;
  passenger?: RideMapPoint | null;
  height?: number;
};
