import { Save } from 'lucide-react';
import { useEffect, useState } from 'react';
import { KNOWN_ALLERGENS, SUPPORTED_CITIES } from '../constants';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { api } from '../services/api';

export function ProfilePage({ onNavigate }) {
  const { token, user, setUser, refreshCart } = useAuth();
  const { notify } = useToast();

  const [name, setName] = useState(user?.name || '');
  const [address, setAddress] = useState(user?.address || '');
  const [city, setCity] = useState(user?.city || 'Bengaluru');
  const [lat, setLat] = useState(String(user?.lat ?? 12.9716));
  const [lng, setLng] = useState(String(user?.lng ?? 77.5946));
  const [diet, setDiet] = useState(user?.diet || 'veg');
  const [allergens, setAllergens] = useState(user?.allergens || []);
  const [budget, setBudget] = useState(user?.default_budget ? String(user.default_budget) : '');
  const [busy, setBusy] = useState(false);
  const [context, setContext] = useState(null);

  useEffect(() => {
    if (!token) return;
    api.getRecommendationsContext(token).then(setContext).catch(() => {});
  }, [token]);

  if (!token || !user) {
    return (
      <main className="mx-auto max-w-xl px-4 py-20 text-center">
        <p className="text-sm text-stone-600 dark:text-stone-400">Sign in to manage your profile.</p>
        <button
          onClick={() => onNavigate('login')}
          className="mt-4 rounded-xl bg-orange-600 px-5 py-2.5 text-sm font-semibold text-white cursor-pointer"
        >
          Sign in
        </button>
      </main>
    );
  }

  const toggleAllergen = (a) => {
    setAllergens((prev) => (prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]));
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const updated = await api.updateProfile(token, {
        name,
        address,
        city,
        lat: Number(lat),
        lng: Number(lng),
        diet,
        allergens,
        default_budget: budget.trim() ? Number(budget) : null,
      });
      setUser(updated);
      await refreshCart();
      notify('Profile and safety guardrails updated.', 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Unable to save profile.', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-2xl px-4 py-10 sm:px-6">
      <h1 className="font-display text-3xl font-bold text-stone-900 dark:text-stone-100">
        Profile & Safety Rules
      </h1>
      <p className="mt-1 text-sm text-stone-600 dark:text-stone-400">
        Changes take effect immediately across both Genie chat and the remote MCP server.
      </p>

      <form
        onSubmit={handleSave}
        className="mt-6 space-y-4 rounded-3xl border border-stone-200 bg-white p-6 dark:border-stone-800 dark:bg-[#171513]"
      >
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-medium text-stone-700 dark:text-stone-300">
              Full Name
            </label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="mt-1 w-full rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 text-sm dark:border-stone-700 dark:bg-stone-900"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-stone-700 dark:text-stone-300">
              City
            </label>
            <select
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="mt-1 w-full rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 text-sm dark:border-stone-700 dark:bg-stone-900"
            >
              {SUPPORTED_CITIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div>
          <label className="block text-xs font-medium text-stone-700 dark:text-stone-300">
            Delivery Address
          </label>
          <input
            type="text"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            className="mt-1 w-full rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 text-sm dark:border-stone-700 dark:bg-stone-900"
          />
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div>
            <label className="block text-xs font-medium text-stone-700 dark:text-stone-300">
              Latitude
            </label>
            <input
              type="number"
              step="any"
              value={lat}
              onChange={(e) => setLat(e.target.value)}
              className="mt-1 w-full rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-sm dark:border-stone-700 dark:bg-stone-900"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-stone-700 dark:text-stone-300">
              Longitude
            </label>
            <input
              type="number"
              step="any"
              value={lng}
              onChange={(e) => setLng(e.target.value)}
              className="mt-1 w-full rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-sm dark:border-stone-700 dark:bg-stone-900"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-stone-700 dark:text-stone-300">
              Default Budget (₹)
            </label>
            <input
              type="number"
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
              className="mt-1 w-full rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-sm dark:border-stone-700 dark:bg-stone-900"
            />
          </div>
        </div>

        <div>
          <label className="block text-xs font-medium text-stone-700 dark:text-stone-300">
            Diet Preference
          </label>
          <div className="mt-1.5 grid grid-cols-2 gap-2 sm:grid-cols-4">
            {['veg', 'jain', 'eggetarian', 'nonveg'].map((d) => (
              <button
                type="button"
                key={d}
                onClick={() => setDiet(d)}
                className={`rounded-lg border px-3 py-2 text-xs font-medium capitalize cursor-pointer ${
                  diet === d
                    ? 'border-orange-600 bg-orange-50 text-orange-700 dark:bg-orange-950/40 dark:text-orange-300'
                    : 'border-stone-200 text-stone-600 dark:border-stone-700 dark:text-stone-400'
                }`}
              >
                {d}
              </button>
            ))}
          </div>
        </div>

        <div>
          <label className="block text-xs font-medium text-stone-700 dark:text-stone-300">
            Blocked Allergens
          </label>
          <div className="mt-1.5 flex flex-wrap gap-2">
            {KNOWN_ALLERGENS.map((a) => (
              <button
                type="button"
                key={a}
                onClick={() => toggleAllergen(a)}
                className={`rounded-lg border px-2.5 py-1.5 text-xs capitalize cursor-pointer ${
                  allergens.includes(a)
                    ? 'border-red-500 bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300'
                    : 'border-stone-200 text-stone-600 dark:border-stone-700 dark:text-stone-400'
                }`}
              >
                {a.replace('_', ' ')}
              </button>
            ))}
          </div>
        </div>

        <button
          type="submit"
          disabled={busy}
          className="inline-flex items-center gap-1.5 rounded-xl bg-orange-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-orange-700 disabled:opacity-50 cursor-pointer"
        >
          <Save className="h-4 w-4" />
          {busy ? 'Saving…' : 'Save Preferences'}
        </button>
      </form>

      {context?.memory.has_history && (
        <section className="mt-6 rounded-2xl border border-stone-200 bg-white p-5 dark:border-stone-800 dark:bg-[#171513]">
          <h2 className="font-display text-lg font-semibold text-stone-900 dark:text-stone-100">
            Preference Memory (safety re-filtered)
          </h2>
          <p className="mt-1 text-xs text-stone-500 dark:text-stone-400">
            Derived from {context.memory.total_orders} past simulated order(s). Any dish conflicting
            with your current diet or allergen list is excluded automatically.
          </p>
          {context.memory.favorite_dishes.length > 0 && (
            <ul className="mt-3 divide-y divide-stone-100 text-sm dark:divide-stone-800">
              {context.memory.favorite_dishes.map((d) => (
                <li key={d.dish_id} className="flex justify-between py-1.5">
                  <span>
                    {d.dish_name} · <span className="text-stone-500">{d.restaurant_name}</span>
                  </span>
                  <span className="font-mono text-xs text-stone-500 tabular-nums">
                    {d.times_ordered}× ordered
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </main>
  );
}
