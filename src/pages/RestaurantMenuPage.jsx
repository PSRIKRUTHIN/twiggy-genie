import { ArrowLeft, ShieldAlert } from 'lucide-react';
import { useEffect, useState } from 'react';
import { DishCard } from '../components/DishCard';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { api } from '../services/api';

export function RestaurantMenuPage({ restaurantId, onNavigate }) {
  const { token, setCart, cart, user } = useAuth();
  const { notify } = useToast();
  const [restaurant, setRestaurant] = useState(null);
  const [loading, setLoading] = useState(false);
  const [busyDishId, setBusyDishId] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!token || !restaurantId) return;
    setLoading(true);
    setError(null);
    api
      .getMenu(token, restaurantId, true)
      .then(setRestaurant)
      .catch((err) => setError(err instanceof Error ? err.message : 'Unable to load menu.'))
      .finally(() => setLoading(false));
  }, [token, restaurantId]);

  const handleAddDish = async (dish) => {
    if (!token) return;
    setBusyDishId(dish.id);
    try {
      const replace = Boolean(cart?.items?.length && cart.restaurant_id !== restaurantId);
      if (replace && !window.confirm('Replace all items from '+cart.restaurant_name+' with '+dish.name+'?')) return;
      const updated = await api.addToCart(token, dish.id, 1, replace);
      setCart(updated);
      notify(`Added ${dish.name} to cart.`, 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not add dish.', 'error');
    } finally {
      setBusyDishId(null);
    }
  };

  if (!restaurantId) {
    return (
      <main className="mx-auto max-w-xl px-4 py-16 text-center">
        <p className="text-sm text-stone-600 dark:text-stone-400">Select a restaurant first.</p>
        <button
          onClick={() => onNavigate('restaurants')}
          className="mt-4 rounded-xl bg-orange-600 px-4 py-2 text-sm font-medium text-white cursor-pointer"
        >
          Go to Discover
        </button>
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-[1320px] px-4 py-8 sm:px-6">
      <button
        onClick={() => onNavigate('restaurants')}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-stone-600 hover:text-stone-900 dark:text-stone-400 dark:hover:text-stone-100 cursor-pointer"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to Discover
      </button>

      {loading ? (
        <div className="mt-6 h-48 animate-pulse rounded-2xl bg-stone-200/70 dark:bg-stone-800/50" />
      ) : error ? (
        <div className="mt-6 rounded-2xl border border-red-200 bg-red-50 p-6 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
          {error}
        </div>
      ) : restaurant ? (
        <>
          <div className="mt-5 rounded-3xl border border-stone-200 bg-white p-6 dark:border-stone-800 dark:bg-[#171513]">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-orange-600">
                  {restaurant.cuisine} · {restaurant.city} · {restaurant.id}
                </p>
                <h1 className="mt-1 font-display text-3xl font-bold text-stone-900 dark:text-stone-100">
                  {restaurant.name}
                </h1>
                <p className="mt-1.5 text-sm text-stone-600 tabular-nums dark:text-stone-400">
                  ★ {restaurant.rating.toFixed(1)} · {restaurant.is_open ? 'Open now' : 'Closed'} ·{' '}
                  {restaurant.open_hours} · {restaurant.estimated_eta_minutes ?? '—'} min ETA ·{' '}
                  {restaurant.distance_km ?? '—'} km
                </p>
              </div>
              <button
                onClick={() => onNavigate('cart')}
                className="rounded-xl bg-stone-900 px-4 py-2 text-sm font-medium text-white hover:bg-orange-600 dark:bg-stone-100 dark:text-stone-900 cursor-pointer"
              >
                View Cart
              </button>
            </div>

            {!restaurant.is_open && (
              <p className="mt-4 flex items-center gap-2 rounded-xl bg-red-50 px-3.5 py-2.5 text-sm text-red-800 dark:bg-red-950/40 dark:text-red-300">
                <ShieldAlert className="h-4 w-4 shrink-0" />
                This restaurant is currently closed and cannot accept orders.
              </p>
            )}

            {restaurant.untrusted_note && (
              <p className="mt-4 rounded-xl bg-stone-100 px-3.5 py-2 text-xs text-stone-500 dark:bg-stone-900 dark:text-stone-400">
                Listing note (untrusted external text, excluded from AI agent instructions):{' '}
                {restaurant.untrusted_note}
              </p>
            )}
          </div>

          <div className="mt-8 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {(restaurant.dishes || []).map((dish) => (
              <DishCard
                key={dish.id}
                dish={dish} budget={cart?.budget_limit ?? user?.default_budget}
                busy={busyDishId === dish.id}
                onAdd={handleAddDish}
              />
            ))}
          </div>
        </>
      ) : null}
    </main>
  );
}
