import { useState } from 'react';
import { Moon, Sun } from 'lucide-react';
import { savePreference } from '../workspace';
import { useToast } from './UI';

const key = 'billflow.color-theme';
type Theme = 'light' | 'dark';

function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#0d0d0f' : '#f2f1f3');
}

export function initializeTheme() {
  try {
    applyTheme(localStorage.getItem(key) === 'dark' ? 'dark' : 'light');
  } catch {
    applyTheme('light');
  }
}

export function ThemeToggle() {
  const toast = useToast();
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === 'dark');

  function toggle() {
    const theme: Theme = dark ? 'light' : 'dark';
    applyTheme(theme);
    setDark(!dark);
    void savePreference(key, theme).catch(() => toast.error('The theme could not be saved.'));
  }

  return (
    <button type="button" className="icon-btn theme-toggle" onClick={toggle}
      aria-label="Dark mode" aria-pressed={dark} title={dark ? 'Use light mode' : 'Use dark mode'}>
      {dark ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
    </button>
  );
}
