import { inr } from '../format';
import { Search, SlidersHorizontal } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { SUPPORTED_CITIES } from '../constants';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { api } from '../services/api';

export function RestaurantsPage({ onNavigate, onSelectRestaurant }) {
  const { token, user } = useAuth();
  const { notify } = useToast();

  const sequence=useRef(0);
  const [city, setCity] = useState(user?.city || 'Bengaluru');
  const [restaurantName,setRestaurantName] = useState('');
  const [veg,setVeg] = useState(false);
  const [dishName, setDishName] = useState('');
  const [cuisine, setCuisine] = useState('');
  const [maxPrice, setMaxPrice] = useState('');
  const [minRating, setMinRating] = useState('');
  const [maxEta, setMaxEta] = useState('');
  const [minSpice, setMinSpice] = useState('');
  const [jainOnly, setJainOnly] = useState(false);
  const [openOnly, setOpenOnly] = useState(true);
  const [results, setResults] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const loadRestaurants = useCallback(async () => {
    if (!token) return;
    const request=++sequence.current;
    setLoading(true);
    setError(null);
    try {
      const res = await api.searchRestaurants(token, {
        city,
        restaurant_name: restaurantName.trim() || undefined,
        veg_only: veg || undefined,
        dish_name: dishName || undefined,
        cuisine: cuisine || undefined,
        max_price: maxPrice ? Number(maxPrice) : undefined,
        min_rating: minRating ? Number(minRating) : undefined,
        max_eta_minutes: maxEta ? Number(maxEta) : undefined,
        min_spice: minSpice ? Number(minSpice) : undefined,
        jain_only: jainOnly || undefined,
        open_only: openOnly,
        limit: 36,
      });
      if(request===sequence.current)setResults(res.restaurants);
    } catch (err) {
      if(request!==sequence.current)return;
      const msg = err instanceof Error ? err.message : 'Unable to fetch restaurants.';
      setError(msg);
      notify(msg, 'error');
    } finally {
      if(request===sequence.current)setLoading(false);
    }
  }, [token, city, restaurantName, veg, dishName, cuisine, maxPrice, minRating, maxEta, minSpice, jainOnly, openOnly, notify]);

  useEffect(() => {
    if (token) {
      const timer = setTimeout(loadRestaurants, 300);
      const tracker=sequence;
      return ()=>{tracker.current++;clearTimeout(timer);};
    }
  }, [token, loadRestaurants]);

  if (!token || !user) {
    return (
      <main className="mx-auto max-w-xl px-4 py-20 text-center">
        <h1 className="font-display text-3xl font-bold text-stone-900 dark:text-stone-100">
          Sign in to discover safe restaurants
        </h1>
        <p className="mt-3 text-sm text-stone-600 dark:text-stone-400">
          Restaurant search automatically filters menus against your diet, allergens, and location
          coords from the live FastAPI backend.
        </p>
        <button
          onClick={() => onNavigate('login')}
          className="mt-6 rounded-xl bg-orange-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-orange-700 cursor-pointer"
        >
          Sign in
        </button>
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-[1320px] px-4 py-8 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-3xl font-bold tracking-tight text-stone-900 dark:text-stone-100">
            Discover Restaurants
          </h1>
          <p className="mt-1 text-sm text-stone-600 dark:text-stone-400">
            Filtered for <span className="font-medium capitalize">{user.diet}</span>
            {user.allergens.length > 0 ? ` · Excluding ${user.allergens.join(', ')}` : ''}
          </p>
        </div>
        <input aria-label="Restaurant name" className="w-full sm:w-auto rounded-xl p-3 border dark:bg-stone-900" placeholder="Restaurant name" value={restaurantName} onChange={e=>setRestaurantName(e.target.value)}/>
        <label><input type="checkbox" checked={veg} onChange={e=>setVeg(e.target.checked)}/> Vegetarian only</label>
        <button className="text-sm font-semibold" onClick={()=>{
          setRestaurantName('');setVeg(false);setDishName('');setCuisine('');setMaxPrice('');
          setMinRating('');setMinSpice('');setMaxEta('');setJainOnly(false);setOpenOnly(true);setCity(user.city);
        }}>Clear filters</button>
        <button
          onClick={loadRestaurants}
          className="inline-flex items-center gap-1.5 rounded-xl bg-stone-900 px-4 py-2 text-sm font-medium text-white hover:bg-orange-600 dark:bg-stone-100 dark:text-stone-900 cursor-pointer"
        >
          <SlidersHorizontal className="h-4 w-4" />
          Apply Filters
        </button>
      </div>

      {/* Filters Bar */}
      <div className="mt-6 grid grid-cols-1 gap-3 rounded-2xl border border-stone-200 bg-white p-4 sm:grid-cols-2 lg:grid-cols-4 dark:border-stone-800 dark:bg-[#171513]">
        <select
          value={city}
          onChange={(e) => setCity(e.target.value)}
          className="rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 text-sm text-stone-900 dark:border-stone-700 dark:bg-stone-900 dark:text-stone-100"
        >
          {SUPPORTED_CITIES.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>

        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-stone-400" />
          <input
            type="text"
            placeholder="Dish name (e.g. Dosa, Biryani)"
            value={dishName}
            onChange={(e) => setDishName(e.target.value)}
            className="w-full rounded-xl border border-stone-300 bg-stone-50 py-2 pl-9 pr-3 text-sm text-stone-900 dark:border-stone-700 dark:bg-stone-900 dark:text-stone-100"
          />
        </div>

        <input
          type="text"
          placeholder="Cuisine (e.g. South Indian)"
          value={cuisine}
          onChange={(e) => setCuisine(e.target.value)}
          className="rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 text-sm text-stone-900 dark:border-stone-700 dark:bg-stone-900 dark:text-stone-100"
        />

        <div className="grid grid-cols-2 gap-2">
          <input
            type="number"
            placeholder="Max ₹"
            value={maxPrice}
            onChange={(e) => setMaxPrice(e.target.value)}
            className="rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-sm text-stone-900 dark:border-stone-700 dark:bg-stone-900 dark:text-stone-100"
          />
          <input
            type="number"
            placeholder="Max ETA"
            value={maxEta}
            onChange={(e) => setMaxEta(e.target.value)}
            className="rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-sm text-stone-900 dark:border-stone-700 dark:bg-stone-900 dark:text-stone-100"
          />
        </div>

        <input
          type="number"
          step="0.1"
          min={0}
          max={5}
          placeholder="Min rating (e.g. 4.0)"
          value={minRating}
          onChange={(e) => setMinRating(e.target.value)}
          className="rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-sm text-stone-900 dark:border-stone-700 dark:bg-stone-900 dark:text-stone-100"
        />

        <input
          type="number"
          min={0}
          max={5}
          placeholder="Min spice (0-5)"
          value={minSpice}
          onChange={(e) => setMinSpice(e.target.value)}
          className="rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-sm text-stone-900 dark:border-stone-700 dark:bg-stone-900 dark:text-stone-100"
        />

        <label className="flex items-center gap-2 px-1 text-sm text-stone-700 dark:text-stone-300 cursor-pointer">
          <input
            type="checkbox"
            checked={jainOnly}
            onChange={(e) => setJainOnly(e.target.checked)}
            className="h-4 w-4 accent-orange-600"
          />
          Jain-friendly only
        </label>

        <label className="flex items-center gap-2 px-1 text-sm text-stone-700 dark:text-stone-300 cursor-pointer">
          <input
            type="checkbox"
            checked={openOnly}
            onChange={(e) => setOpenOnly(e.target.checked)}
            className="h-4 w-4 accent-orange-600"
          />
          Open restaurants only
        </label>
      </div>

      {/* Results */}
      {error ? (
        <div className="mt-8 rounded-2xl border border-red-200 bg-red-50 p-6 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
          {error}
        </div>
      ) : loading ? (
        <div className="mt-8 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, idx) => (
            <div
              key={idx}
              className="h-40 animate-pulse rounded-2xl border border-stone-200 bg-stone-200/60 dark:border-stone-800 dark:bg-stone-800/50"
            />
          ))}
        </div>
      ) : results.length === 0 ? (
        <div className="mt-10 rounded-2xl border border-stone-200 bg-white p-10 text-center dark:border-stone-800 dark:bg-[#171513]">
          <p className="font-display text-lg font-semibold text-stone-900 dark:text-stone-100">
            No restaurants match those filters
          </p>
          <p className="mt-1 text-sm text-stone-500 dark:text-stone-400">
            Try raising your max price, max ETA, or switching cities.
          </p>
        </div>
      ) : (
        <div className="mt-8 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {results.map((rest) => (
            <button
              key={rest.id}
              type="button"
              onClick={() => onSelectRestaurant(rest.id)}
              className="flex flex-col justify-between rounded-2xl border border-stone-200 bg-white p-5 text-left transition-colors hover:border-orange-400 dark:border-stone-800 dark:bg-[#171513] dark:hover:border-orange-600 cursor-pointer"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <p className="text-xs font-medium uppercase tracking-wide text-stone-500 dark:text-stone-400">
                    {rest.cuisine} · {rest.city}
                  </p>
                  <span className="font-mono text-xs font-semibold text-stone-900 tabular-nums dark:text-stone-100">
                    ★ {rest.rating.toFixed(1)}
                  </span>
                </div>
                <h2 className="mt-1.5 font-display text-lg font-semibold text-stone-900 dark:text-stone-100">
                  {rest.name}
                </h2>
                <p className="mt-1 text-xs text-stone-500 tabular-nums dark:text-stone-400">
                  {rest.is_open ? 'Open' : 'Closed'} · {rest.open_hours} ·{' '}
                  {rest.estimated_eta_minutes ?? '—'} min fastest · {rest.distance_km?.toFixed(1) ?? '—'} km
                </p>
              </div>

              {rest.matching_dishes && rest.matching_dishes.length > 0 && (
                <p className="mt-4 border-t border-stone-100 pt-3 text-xs text-stone-600 dark:border-stone-800 dark:text-stone-400">
                  Top match: {rest.matching_dishes[0].name} ({inr(rest.matching_dishes[0].estimated_total)} incl. fees · {rest.matching_dishes[0].eta_minutes} min)
                </p>
              )}
              <span className="mt-3 font-semibold text-orange-700 dark:text-orange-300">View menu →</span>
            </button>
          ))}
        </div>
      )}
    </main>
  );
}
