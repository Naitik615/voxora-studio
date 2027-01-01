export type Me = {
  id: string;
  email: string;
  full_name?: string;
  tier: 'standard' | 'premium';
  email_verified?: boolean;
  approved?: boolean;
  product_slots?: number;
};

export type ProductSlots = {
  product_slots: number;
  used_slots: number;
  available_slots: number;
  slot_price_inr: number;
  slot_price_paise: number;
  pending_utr?: string | null;
  upi_configured?: boolean;
  test_mode: boolean;
};

export type Product = {
  id: string;
  name: string;
  description: string;
  status: string;
  confirmed: boolean;
  photo_count: number;
};

export type Photo = {
  id: string;
  filename: string;
  angle: string;
  azimuth_deg?: number | null;
  elevation_deg?: number | null;
  mask_revision?: string | null;
  mask_approved?: boolean;
};

export type ProductProfile = {
  shape: string;
  colors: string;
  materials: string;
  label_text: string;
  fine_details: string;
  uncertain_details: string;
};

export type Project = {
  id: string;
  name: string;
  status: string;
  product_id: string | null;
  product_name: string | null;
  product_verified: boolean;
  order_state: string;
  amount_paise?: number | null;
};

export type Scene = {
  title: string;
  seconds: number;
  visual: string;
  camera: string;
  on_screen_text: string;
  product_angle: string;
  product_role?: 'isolated' | 'interaction' | 'absent';
};

export type Storyboard = {
  summary: string;
  scenes: Scene[];
};

export type Quality = 'standard' | 'high' | 'cinema';
export type Quote = {
  amount_paise: number;
  amount_inr: number;
  currency: string;
  seconds: number;
  scene_count: number;
  test_mode: boolean;
};

export type StoryState = {
  revision: string;
  has_profile: boolean;
  profile: ProductProfile;
  brief: {
    video_type: string;
    duration_seconds: number;
    theme: string;
    audience: string;
    goal: string;
    slots: Record<string, string>;
    understanding_pct: number;
  };
  messages: { role: string; content: string }[];
  storyboard_stale?: boolean;
  storyboard: Storyboard | null;
  storyboard_hash: string | null;
  quote: Quote;
  quality_quotes?: Record<Quality,Quote>;
};

export type JobStatus = {
  id?: string;
  state: string;
  error?: string | null;
  result?: Record<string, unknown> | null;
};

export type Order = {
  state: string;
  amount_paise?: number;
  currency?: string;
  generator?: string;
  issue?: string | null;
  test_mode: boolean;
  details?: { seconds?: number; quality?: Quality; quote_id?:string; confirmed_at?:string };
};
