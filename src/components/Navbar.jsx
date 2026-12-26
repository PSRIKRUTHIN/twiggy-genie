import {
  ClipboardCheck,
  History,
  Menu,
  MessageSquare,
  Moon,
  ShoppingBag,
  Sun,
  Users,
  UtensilsCrossed,
  X,
} from 'lucide-react';
import { useState } from 'react';
import { useAuth } from '../hooks/useAuth';
import { useTheme } from '../hooks/useTheme';

const NAV_ITEMS = [
  { id: 'chat', label: 'Genie', icon: MessageSquare },
  { id: 'restaurants', label: 'Discover', icon: UtensilsCrossed },
  { id: 'groups', label: 'Groups', icon: Users, auth: true },
  { id: 'history', label: 'Orders', icon: History, auth: true },
  { id: 'evals', label: 'Evals', icon: ClipboardCheck },
];

export function Navbar({ route, onNavigate }) {
  const { user, cart, logout } = useAuth();
  const { dark, toggle } = useTheme();
  const [mobileOpen, setMobileOpen] = useState(false);

  const itemCount = cart?.item_count ?? 0;

  return (
    <header className="sticky top-0 z-40 h-16 border-b border-stone-200/80 bg-[#faf7f2]/90 backdrop-blur-md dark:border-stone-800 dark:bg-[#12100e]/90">
      <div className="mx-auto flex h-full max-w-[1440px] items-center justify-between gap-1 px-2 sm:gap-4 sm:px-6">
        {/* Left: Brand */}
        <button
          onClick={() => onNavigate('landing')}
          className="flex shrink-0 items-center gap-1 sm:gap-2.5 text-left whitespace-nowrap cursor-pointer"
        >
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-orange-600 text-white">
            <UtensilsCrossed className="h-4 w-4" />
          </span>
          <span className="font-display text-base sm:text-lg font-bold tracking-tight text-stone-900 dark:text-stone-100">
            Twiggy Genie
          </span>
        </button>

        {/* Center: Primary Navigation */}
        <nav className="hidden items-center gap-1 xl:flex">
          {NAV_ITEMS.filter((it) => !it.auth || Boolean(user)).map((item) => {
            const Icon = item.icon;
            const active = route === item.id || (item.id === 'restaurants' && route === 'menu');
            return (
              <button
                key={item.id}
                onClick={() => onNavigate(item.id)}
                className={`flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium whitespace-nowrap transition-colors cursor-pointer ${
                  active
                    ? 'bg-stone-900 text-stone-50 dark:bg-stone-100 dark:text-stone-900'
                    : 'text-stone-600 hover:bg-stone-200/60 hover:text-stone-900 dark:text-stone-400 dark:hover:bg-stone-800 dark:hover:text-stone-100'
                }`}
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </button>
            );
          })}
        </nav>

        {/* Right: Actions */}
        <div className="flex shrink-0 items-center gap-2">
          <button
            onClick={toggle}
            aria-label="Toggle color theme"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-stone-200 text-stone-600 transition-colors hover:bg-stone-200/60 dark:border-stone-800 dark:text-stone-300 dark:hover:bg-stone-800 cursor-pointer"
          >
            {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>

          {user ? (
            <>
              <button
                onClick={() => onNavigate('cart')}
                className="flex h-9 shrink-0 items-center gap-1.5 rounded-lg border border-stone-200 px-3 text-sm font-medium text-stone-800 whitespace-nowrap transition-colors hover:bg-stone-200/60 dark:border-stone-800 dark:text-stone-200 dark:hover:bg-stone-800 cursor-pointer"
              >
                <ShoppingBag className="h-4 w-4 text-orange-600" />
                <span className="tabular-nums">{itemCount}</span>
              </button>
              <button
                onClick={() => onNavigate('profile')}
                className="hidden h-9 shrink-0 items-center rounded-lg px-2.5 text-sm font-medium text-stone-700 whitespace-nowrap transition-colors hover:bg-stone-200/60 dark:text-stone-300 dark:hover:bg-stone-800 sm:flex cursor-pointer"
              >
                {user.name.split(' ')[0]}
              </button>
              <button
                onClick={() => {
                  logout();
                  onNavigate('landing');
                }}
                className="hidden h-9 shrink-0 items-center rounded-lg border border-stone-200 px-3 text-sm font-medium text-stone-600 whitespace-nowrap hover:bg-stone-200/60 dark:border-stone-800 dark:text-stone-300 dark:hover:bg-stone-800 sm:flex cursor-pointer"
              >
                Sign out
              </button>
            </>
          ) : (
            <>
              <button
                onClick={() => onNavigate('login')}
                className="hidden h-9 shrink-0 items-center rounded-lg px-3 text-sm font-medium text-stone-700 whitespace-nowrap hover:bg-stone-200/60 dark:text-stone-300 dark:hover:bg-stone-800 sm:flex cursor-pointer"
              >
                Sign in
              </button>
              <button
                onClick={() => onNavigate('register')}
                className="flex h-9 shrink-0 items-center rounded-lg bg-orange-700 px-2 sm:px-4 text-sm font-medium text-white whitespace-nowrap transition-colors hover:bg-orange-700 cursor-pointer"
              >
                Get started
              </button>
            </>
          )}

          <button
            onClick={() => setMobileOpen((o) => !o)}
            aria-label="Toggle menu"
            className="flex h-9 w-9 items-center justify-center rounded-lg border border-stone-200 text-stone-700 xl:hidden dark:border-stone-800 dark:text-stone-300 cursor-pointer"
          >
            {mobileOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
          </button>
        </div>
      </div>

      {/* Mobile Dropdown */}
      {mobileOpen && (
        <div className="border-b border-stone-200 bg-[#faf7f2] px-4 py-3 xl:hidden dark:border-stone-800 dark:bg-[#12100e]">
          <div className="flex flex-col gap-1">
            {NAV_ITEMS.filter((it) => !it.auth || Boolean(user)).map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  onClick={() => {
                    onNavigate(item.id);
                    setMobileOpen(false);
                  }}
                  className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium text-stone-700 hover:bg-stone-200/60 dark:text-stone-200 dark:hover:bg-stone-800 cursor-pointer"
                >
                  <Icon className="h-4 w-4" />
                  {item.label}
                </button>
              );
            })}
            {user ? (
              <>
                <button
                  onClick={() => {
                    onNavigate('profile');
                    setMobileOpen(false);
                  }}
                  className="rounded-lg px-3 py-2 text-left text-sm font-medium text-stone-700 hover:bg-stone-200/60 dark:text-stone-200 dark:hover:bg-stone-800 cursor-pointer"
                >
                  Profile & Safety ({user.diet})
                </button>
                <button
                  onClick={() => {
                    logout();
                    onNavigate('landing');
                    setMobileOpen(false);
                  }}
                  className="rounded-lg px-3 py-2 text-left text-sm font-medium text-red-600 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/30 cursor-pointer"
                >
                  Sign out
                </button>
              </>
            ) : (
              <button
                onClick={() => {
                  onNavigate('login');
                  setMobileOpen(false);
                }}
                className="rounded-lg px-3 py-2 text-left text-sm font-medium text-stone-700 hover:bg-stone-200/60 dark:text-stone-200 dark:hover:bg-stone-800 cursor-pointer"
              >
                Sign in
              </button>
            )}
          </div>
        </div>
      )}
    </header>
  );
}
