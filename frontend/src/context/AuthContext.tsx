import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { landingFor, migrateOnboardingLogo, primeOnboarding, readOnboarding, saveOnboarding, type Region, type OnboardingState } from '../onboarding/state';
import { clearWorkspace, initializeWorkspace, workspaceValue } from '../workspace';
import { useToast } from '../components/UI';
import { useNavigate } from 'react-router-dom';
import {
  api,
  clearTokens,
  getRefreshToken,
  getToken,
  setTokenResponse,
} from '../api/client';
import type {
  AuthUser,
  Business,
  GoogleRegistration,
  LoginResponse,
  MessageResponse,
  RegisterPayload,
} from '../types';

type GoogleSignup = { details: GoogleRegistration; region: Region };

interface AuthContextValue {
  user: AuthUser | null;
  business: Business | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (payload: RegisterPayload, region: Region) => Promise<void>;
  signInWithGoogle: (code: string, signup?: GoogleSignup) => Promise<void>;
  logout: () => Promise<void>;
  setBusiness: (business: Business | null) => void;
  refreshProfile: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

async function loadBusiness(user: AuthUser, warn: (message: string) => void): Promise<Business | null> {
  const token = getToken();
  const business = await api.get<Business>('/business').catch(() => null);
  if (!business || business.id !== user.business_id || token !== getToken()) return business;
  for (const warning of await initializeWorkspace(user)) warn(warning);
  primeOnboarding(user.id, workspaceValue<OnboardingState>('onboarding'));
  if (user.role !== 'owner') return business;
  // Keep the legacy copy if saving fails, so the next profile load can retry.
  return migrateOnboardingLogo(user.id, business, logo_url => api.patch<Business>('/business', { logo_url }))
    .catch(() => business);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const { show } = useToast();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [business, setBusiness] = useState<Business | null>(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();

  const refreshProfile = useCallback(async () => {
    if (!getToken()) return;
    const me = await api.get<AuthUser>('/auth/me');
    const biz = await loadBusiness(me, message => show(message, 'error'));
    setUser({ ...me, business_name: me.business_name || biz?.name });
    if (biz) setBusiness(biz);
  }, [show]);

  useEffect(() => {
    let active = true;
    (async () => {
      if (!getToken()) {
        if (active) setLoading(false);
        return;
      }
      try {
        const me = await api.get<AuthUser>('/auth/me');
        if (!active) return;
        const biz = await loadBusiness(me, message => show(message, 'error'));
        if (!active) return;
        setUser({ ...me, business_name: me.business_name || biz?.name });
        if (biz) setBusiness(biz);
      } catch {
        if (active) {
          clearTokens();
          setUser(null);
        }
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [show]);

  const establishSession = useCallback(async (data: LoginResponse, region?: Region) => {
    clearWorkspace();
    setTokenResponse(data);
    const biz = await loadBusiness(data.user, message => show(message, 'error'));
    if (region && !readOnboarding(data.user.id)) {
      await saveOnboarding(data.user.id, { region, step: 1, done: {} });
    }
    setBusiness(biz);
    setUser({ ...data.user, business_name: biz?.name ?? data.user.business_name });
    navigate(landingFor(data.user), { replace: true });
  }, [navigate, show]);

  const login = useCallback(async (email: string, password: string) => {
    const data = await api.post<LoginResponse>('/auth/login', { email, password });
    await establishSession(data);
  }, [establishSession]);

  const register = useCallback(async (payload: RegisterPayload, region: Region) => {
    const data = await api.post<LoginResponse>('/auth/register', payload);
    await establishSession(data, region);
  }, [establishSession]);

  const signInWithGoogle = useCallback(async (code: string, signup?: GoogleSignup) => {
    const data = await api.signInWithGoogle(code, signup?.details);
    await establishSession(data, data.new_account ? signup?.region : undefined);
  }, [establishSession]);

  const logout = useCallback(async () => {
    const refreshToken = getRefreshToken();
    if (refreshToken) {
      try {
        await api.post<MessageResponse>('/auth/logout', { refresh_token: refreshToken });
      } catch {
        // Always clear local session even when the server call fails.
      }
    }
    clearTokens();
    clearWorkspace();
    setUser(null);
    setBusiness(null);
    navigate('/login', { replace: true });
  }, [navigate]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      business,
      loading,
      login,
      register,
      signInWithGoogle,
      logout,
      setBusiness,
      refreshProfile,
    }),
    [user, business, loading, login, register, signInWithGoogle, logout, refreshProfile],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside AuthProvider');
  return context;
}
