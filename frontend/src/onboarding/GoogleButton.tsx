import { useEffect, useRef, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { api } from '../api/client';
import type { GoogleRegistration } from '../types';
import type { Region } from './state';

interface GoogleResponse { code?: string; error?: string }
interface GoogleOAuth {
  initCodeClient(options: {
    client_id: string;
    scope: string;
    ux_mode: 'popup';
    callback: (response: GoogleResponse) => void;
    error_callback: () => void;
  }): { requestCode: () => void };
}

type GoogleWindow = Window & { google?: { accounts: { oauth2: GoogleOAuth } } };
let library: Promise<GoogleOAuth> | undefined;

function loadGoogle() {
  const getOAuth = () => (window as GoogleWindow).google?.accounts.oauth2;
  const loaded = getOAuth();
  if (loaded) return Promise.resolve(loaded);
  library ??= new Promise<GoogleOAuth>((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://accounts.google.com/gsi/client';
    script.async = true;
    const fail = () => {
      script.remove();
      library = undefined;
      reject(new Error('Could not load Google sign-in.'));
    };
    script.onload = () => {
      const oauth = getOAuth();
      if (oauth) resolve(oauth);
      else fail();
    };
    script.onerror = fail;
    document.head.appendChild(script);
  });
  return library;
}

export function GoogleButton({
  registration,
  disabled,
  onError,
  onBusyChange,
}: {
  registration?: () => { details: GoogleRegistration; region: Region } | null;
  disabled?: boolean;
  onError: (message: string) => void;
  onBusyChange: (busy: boolean) => void;
}) {
  const { signInWithGoogle } = useAuth();
  const [google, setGoogle] = useState<{ oauth: GoogleOAuth; clientId: string } | null>();
  const [busy, setBusy] = useState(false);
  const mounted = useRef(false);

  useEffect(() => {
    let active = true;
    mounted.current = true;
    async function init() {
      try {
        const { client_id } = await api.get<{ client_id: string }>('/auth/google/config');
        if (!active) return;
        if (!client_id) {
          setGoogle(null);
          return;
        }
        const oauth = await loadGoogle();
        if (active) setGoogle({ oauth, clientId: client_id });
      } catch {
        if (active) setGoogle(null);
      }
    }
    void init();
    return () => { active = false; mounted.current = false; };
  }, []);

  function start() {
    if (!google) return;
    const signup = registration?.();
    if (registration && !signup) return;

    function markBusy(next: boolean) {
      if (!mounted.current) return;
      setBusy(next);
      onBusyChange(next);
    }

    function fail(message: string) {
      if (!mounted.current) return;
      markBusy(false);
      onError(message);
    }

    markBusy(true);
    onError('');
    try {
      google.oauth.initCodeClient({
        client_id: google.clientId,
        scope: 'openid email',
        ux_mode: 'popup',
        callback: async ({ code }) => {
          if (!mounted.current) return;
          if (!code) {
            fail('Google sign-in did not finish. Please try again.');
            return;
          }
          try {
            await signInWithGoogle(code, signup ?? undefined);
          } catch (error) {
            fail(error instanceof Error ? error.message : 'Could not sign in with Google.');
          } finally {
            markBusy(false);
          }
        },
        error_callback: () => fail('Google sign-in was closed or blocked. Please try again.'),
      }).requestCode();
    } catch {
      fail('Could not open Google sign-in. Please try again.');
    }
  }

  if (!registration && !google) return null;

  return (
    <div className="onb-google">
      <button
        type="button"
        className="btn btn--secondary btn--lg btn--full"
        disabled={disabled || busy || !google}
        aria-describedby={google === null ? 'google-availability' : undefined}
        onClick={start}
      >
        <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
          <path fill="#4285F4" d="M43.6 24.5c0-1.4-.1-2.8-.4-4.1H24v7.8h11a9.4 9.4 0 0 1-4.1 6.2v5h6.7c3.9-3.6 6-8.8 6-14.9Z" />
          <path fill="#34A853" d="M24 44c5.5 0 10.2-1.8 13.6-4.6l-6.7-5c-1.8 1.2-4.1 1.9-6.9 1.9-5.4 0-10-3.7-11.6-8.6H5.5v5.2A20.4 20.4 0 0 0 24 44Z" />
          <path fill="#FBBC05" d="M12.4 27.7a12.4 12.4 0 0 1 0-7.4v-5.2H5.5a20.1 20.1 0 0 0 0 17.8Z" />
          <path fill="#EA4335" d="M24 11.7c3 0 5.6 1 7.7 3l5.8-5.8A19.5 19.5 0 0 0 24 4 20.4 20.4 0 0 0 5.5 15.1l6.9 5.2c1.6-4.9 6.2-8.6 11.6-8.6Z" />
        </svg>
        {busy ? 'Connecting to Google…' : registration ? 'Sign up with Google' : 'Sign in with Google'}
      </button>
      {google === null && <p id="google-availability" className="onb-hint">Google sign-in is currently unavailable.</p>}
    </div>
  );
}
