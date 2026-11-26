/** Mirrors src/viettravel/protocol/events.py - the web integration contract. */

export type Verdict = "good" | "caution" | "bad";
export type AlertLevel = "low" | "medium" | "high";

export interface AgentMessage {
  type: "agent_message";
  text: string;
  lang: string;
}

export interface WeatherDay {
  date: string;
  temp_min: number;
  temp_max: number;
  rain_chance: number;
  conditions: string;
  weather_code: number;
}

export interface WeatherCardEvent {
  type: "weather_card";
  location: string;
  date_range: string;
  days: WeatherDay[];
  verdict: Verdict;
  summary: string;
}

export interface TrafficAlertEvent {
  type: "traffic_alert";
  level: AlertLevel;
  reason: string;
  source: string;
}

export interface PlanStop {
  name: string;
  description: string;
  lat: number | null;
  lon: number | null;
  suggested_duration_hours: number;
  order: number;
}

export interface PlanDay {
  date: string;
  title: string;
  notes: string;
  stops: PlanStop[];
}

export interface PlanCardEvent {
  type: "plan_card";
  plan_id: string;
  /** Trip the plan belongs to (every saved plan is trip-backed). */
  trip_id?: string | null;
  title: string;
  destination: string;
  days: PlanDay[];
  tips: string[];
}

export interface RouteStop {
  name: string;
  lat: number | null;
  lon: number | null;
  arrival_order: number;
}

export interface RouteLeg {
  from_stop: string;
  to_stop: string;
  distance_km: number;
  duration_min: number;
}

/** Where a drawn line came from. `straight_line` means OSRM was unreachable
 *  and the distance is a crow-flies estimate, so the UI must say so. */
export type GeometrySource = "osrm" | "straight_line";

/** Polyline point in Leaflet order: [lat, lon]. */
export type LatLon = [number, number];

export interface RouteCardEvent {
  type: "route_card";
  stops: RouteStop[];
  legs: RouteLeg[];
  total_distance_km: number;
  total_duration_min: number;
  order_optimized: boolean;
  geometry: LatLon[];
  geometry_source: GeometrySource;
}

export interface PlaceRef {
  id: string;
  name: string;
  lat: number;
  lon: number;
  kind: string;
  province: string;
  popularity: number;
  distance_from_route_km: number | null;
  selected: boolean;
}

export interface MapCardEvent {
  type: "map_card";
  title: string;
  places: PlaceRef[];
  origin: PlaceRef | null;
  destination: PlaceRef | null;
  route_geometry: LatLon[];
  geometry_source: GeometrySource;
  corridor_km: number | null;
  total_distance_km: number | null;
  total_duration_min: number | null;
}

export interface AskUserOption {
  value: string;
  label: string;
}

export interface AskUserEvent {
  type: "ask_user";
  question_id: string;
  question: string;
  options: AskUserOption[];
  free_text_allowed: boolean;
}

export interface SuggestionEvent {
  type: "suggestion";
  kind: "alternative_location" | "better_dates" | "go_ahead" | "general";
  text: string;
  alternatives: string[];
}

export interface StatusEvent {
  type: "status";
  message: string;
  reason?: string | null;
}

/** A tier-3 action awaiting the user's decision. `args` is the literal
 *  payload that will execute; `effect` is rule-built, not model-written.
 *  Answer via the ask_user card that follows (same question id). */
export interface ApprovalRequestEvent {
  type: "approval_request";
  approval_id: string;
  tool: string;
  args: Record<string, unknown>;
  effect: string;
  reversible: boolean;
}

export interface ApprovalResultEvent {
  type: "approval_result";
  approval_id: string;
  tool: string;
  decision: "approved" | "rejected" | "cancelled" | "expired";
  feedback?: string;
}

export interface ErrorEvent {
  type: "error";
  code: string;
  message: string;
}

/** Row in the conversation-history list (GET /api/chat/sessions). */
export interface ChatSessionMeta {
  id: string;
  trip_id: string | null;
  updated_at: number;
  title: string;
}

/** One text turn of a stored conversation (GET /api/chat/sessions/{id}). */
export interface ChatTranscriptMessage {
  role: "user" | "assistant";
  text: string;
}

export interface RefusalEvent {
  type: "refusal";
  reason: "off_topic" | "harmful" | "policy";
  message: string;
}

export type ChatEvent =
  | AgentMessage
  | WeatherCardEvent
  | TrafficAlertEvent
  | PlanCardEvent
  | RouteCardEvent
  | MapCardEvent
  | AskUserEvent
  | SuggestionEvent
  | StatusEvent
  | ApprovalRequestEvent
  | ApprovalResultEvent
  | ErrorEvent
  | RefusalEvent;

/** Rows in the plans table (payload holds a serialized PlanCardEvent). */
export interface PlanRow {
  id: string;
  trip_id: string | null;
  user_id: string;
  version: number;
  status: "suggested" | "finalized";
  author_email: string;
  payload: Omit<PlanCardEvent, "type">;
  created_at: string | number;
}

export interface TripRow {
  id: string;
  user_id: string;
  title: string;
  destination: string | null;
  status: string;
  start_date: string | null;
  end_date: string | null;
  followed: boolean;
  budget: number | null;
  notes: string | null;
  final_plan_id: string | null;
  role?: "owner" | "member";
  created_at: string;
}

export interface TripMember {
  user_id: string;
  email: string;
  role: "owner" | "member";
  joined_at: number;
}

export const TRIP_STATUSES = ["draft", "planning", "ongoing", "completed", "cancelled"] as const;
export type TripStatus = (typeof TRIP_STATUSES)[number];

export interface ExpenseRow {
  id: string;
  pending_offline?: boolean;
  trip_id: string;
  user_id?: string;
  location: string;
  description: string;
  amount: number;
  category: string;
  spent_at: string | null;
  author_email?: string;
  can_edit?: boolean;
  payer_user_id: string;
  payer_email?: string;
  participant_user_ids: string[];
  participants?: { user_id: string; email: string; amount: number }[];
}

export interface TripInvite {
  id: string;
  trip_id: string;
  code: string;
  active: number;
  created_at: number;
  expires_at: number | null;
}

export interface InviteResponseRow {
  email: string;
  status: "accepted" | "declined";
  responded_at: number;
}

export interface PollOption {
  id: string;
  poll_id: string;
  label: string;
  plan_id: string | null;
  position: number;
  vote_count: number;
}

export interface TripPoll {
  id: string;
  trip_id: string;
  title: string;
  kind: "destination" | "itinerary";
  status: "open" | "closed";
  selected_option_id: string | null;
  created_at: number;
  closed_at: number | null;
  my_option_id: string | null;
  options: PollOption[];
}

export interface ExpenseBalance {
  user_id: string;
  email: string;
  balance: number;
}

export interface Settlement {
  from_user_id: string;
  from_email: string;
  to_user_id: string;
  to_email: string;
  amount: number;
}

export interface TripDetail {
  trip: TripRow;
  current_user_id: string;
  role: "owner" | "member";
  members: TripMember[];
  latest_plan: Omit<PlanCardEvent, "type"> | null;
  plan_suggestions: PlanRow[];
  expenses: ExpenseRow[];
  expense_balances: ExpenseBalance[];
  settlements: Settlement[];
  polls: TripPoll[];
  invite: TripInvite | null;
  invite_responses: InviteResponseRow[];
  totals_by_location: Record<string, number>;
  total_spent: number;
}

// --------------------------------------------------- offline places catalog
// Mirrors the dataset written by scripts/build_places_dataset.py.

/** A place as stored in IndexedDB, expanded from the compact index rows. */
export interface Place {
  id: string;
  name: string;
  name_norm: string;
  address?: string;
  province_id: string;
  lat: number;
  lon: number;
  kind: string;
  popularity: number;
}

export interface Province {
  id: string;
  name: string;
  name_en: string;
  type: string;
  region: string;
  subregion: string;
  aliases: string[];
  lat: number | null;
  lon: number | null;
  bbox: [number, number, number, number] | null;
  place_count: number;
  cities: string[];
}

export interface PlacesManifest {
  version: string;
  generated_at: string;
  source: string;
  provinces: Province[];
  counts: { provinces: number; places: number; crawled: number };
}

/** Compact row shape of places.min.json, before expansion. */
export interface CompactPlace {
  id: string;
  n: string;
  na: string;
  p: string;
  lat: number;
  lon: number;
  k: string;
  s: number;
}

/** Admin-curated extras for a catalog place (GET /api/places/meta).
 *  Places without a metadata row simply get this default. */
export interface PlaceMeta {
  description: string;
  tags: string[];
  images: string[];
}

export const EMPTY_PLACE_META: PlaceMeta = { description: "", tags: [], images: [] };

/** One row of GET /api/admin/places: a catalog place merged with its meta
 *  plus the dataset's own OSM fields the admin can prefill from. */
export interface AdminPlaceRow {
  id: string;
  name: string;
  name_en: string;
  address: string;
  lat: number;
  lon: number;
  kind: string;
  popularity: number;
  province: string;
  meta: PlaceMeta;
  catalog_description: string;
  catalog_image: string;
  website: string;
}

// ------------------------------------------------------- manual route plans

export interface RouteStopRef {
  id: string;
  name: string;
  lat: number;
  lon: number;
  kind: string;
  province: string;
  order: number;
}

/** The route the user drew on /planner, as stored in the route_plans table. */
export interface RoutePlan {
  id: string;
  user_id: string;
  trip_id: string | null;
  name: string;
  origin: RouteStopRef | null;
  destination: RouteStopRef | null;
  stops: RouteStopRef[];
  geometry: LatLon[];
  geometry_source: GeometrySource;
  corridor_km: number;
  total_distance_km: number | null;
  total_duration_min: number | null;
  optimize_order: boolean;
}

/** Result of POST /api/route (and of the offline straight-line fallback). */
export interface RouteResult {
  stops: RouteStop[];
  legs: RouteLeg[];
  total_distance_km: number;
  total_duration_min: number;
  order_optimized: boolean;
  geometry: LatLon[];
  geometry_source: GeometrySource;
}
