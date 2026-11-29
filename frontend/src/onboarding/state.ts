import type { AuthUser, Business } from '../types';
import type { GstSettings } from '../gst';

export const regions = {
  IN: ['India', 'INR', 'Asia/Kolkata', 'en'],
  AU: ['Australia', 'AUD', 'Australia/Sydney', 'en'],
  BD: ['Bangladesh', 'BDT', 'Asia/Dhaka', 'bn'],
  CA: ['Canada', 'CAD', 'America/Toronto', 'en'],
  FR: ['France', 'EUR', 'Europe/Paris', 'fr'],
  DE: ['Germany', 'EUR', 'Europe/Berlin', 'de'],
  IE: ['Ireland', 'EUR', 'Europe/Dublin', 'en'],
  MY: ['Malaysia', 'MYR', 'Asia/Kuala_Lumpur', 'ms'],
  NP: ['Nepal', 'NPR', 'Asia/Kathmandu', 'ne'],
  NL: ['Netherlands', 'EUR', 'Europe/Amsterdam', 'nl'],
  NZ: ['New Zealand', 'NZD', 'Pacific/Auckland', 'en'],
  PH: ['Philippines', 'PHP', 'Asia/Manila', 'en'],
  SA: ['Saudi Arabia', 'SAR', 'Asia/Riyadh', 'ar'],
  SG: ['Singapore', 'SGD', 'Asia/Singapore', 'en'],
  ZA: ['South Africa', 'ZAR', 'Africa/Johannesburg', 'en'],
  ES: ['Spain', 'EUR', 'Europe/Madrid', 'es'],
  LK: ['Sri Lanka', 'LKR', 'Asia/Colombo', 'si'],
  AE: ['United Arab Emirates', 'AED', 'Asia/Dubai', 'ar'],
  GB: ['United Kingdom', 'GBP', 'Europe/London', 'en'],
  US: ['United States', 'USD', 'America/New_York', 'en'],
  OTHER: ['Other region', 'USD', 'UTC', 'en'],
} as const;

export type Region = keyof typeof regions;
export type Task = 'profile' | 'payments' | 'client' | 'invoice';

interface SetupDetails {
  name: string;
  address: string;
  industry: string;
  slug: string;
  currency: string;
  timeZone: string;
  language: string;
  taxId: string;
  gst?: GstSettings;
  logo?: string; // Legacy local logo, imported into the business profile on sign-in.
}

export interface OnboardingState {
  region: Region;
  step: 1 | 2;
  details?: SetupDetails;
  finished?: boolean;
  skipWelcome?: boolean;
  done: Partial<Record<Task, boolean>>;
}

const inMemory = new Map<string, OnboardingState>();
const storageKey = (id: string) => `billflow.onboarding.v1.${id}`;

export function readOnboarding(id: string): OnboardingState | null {
  if (inMemory.has(id)) return inMemory.get(id)!;
  try {
    const stored = localStorage.getItem(storageKey(id));
    return stored ? JSON.parse(stored) as OnboardingState : null;
  } catch {
    return null;
  }
}

export function saveOnboarding(id: string, state: OnboardingState) {
  inMemory.set(id, state);
  try {
    localStorage.setItem(storageKey(id), JSON.stringify(state));
  } catch {
    // The current session still works if storage is blocked or full.
  }
}

export async function migrateOnboardingLogo(
  id: string,
  business: Business,
  saveLogo: (logo: string) => Promise<Business>,
): Promise<Business> {
  const state = readOnboarding(id);
  if (!state?.finished || !state.details?.logo) return business;
  const updated = business.logo_url ? business : await saveLogo(state.details.logo);
  const { logo: _legacyLogo, ...details } = state.details;
  saveOnboarding(id, { ...state, details });
  return updated;
}

export function landingFor(user: AuthUser) {
  if (user.role !== 'owner') return '/pos';
  const onboarding = readOnboarding(user.id);
  if (!onboarding) return '/admin';
  if (!onboarding.finished) return '/setup';
  return onboarding.skipWelcome ? '/admin' : '/welcome';
}

export function defaultRegion(): Region {
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (timeZone === 'Asia/Calcutta') return 'IN';
  const matches = Object.entries(regions).find(([, values]) => values[2] === timeZone);
  if (matches && matches[0] !== 'OTHER') return matches[0] as Region;
  for (const language of navigator.languages) {
    const region = new Intl.Locale(language).region;
    if (region && Object.prototype.hasOwnProperty.call(regions, region)) return region as Region;
  }
  return 'IN';
}

export function defaultsFor(region: Region) {
  const [, currency, timeZone, language] = regions[region];
  return { currency, timeZone, language };
}

export function portalSlug(name: string) {
  return name.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
    .replace(/[^a-z0-9]+/g, '-').slice(0, 48).replace(/^-+|-+$/g, '');
}
