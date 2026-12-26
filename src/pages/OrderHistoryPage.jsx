import { ist, inr } from '../format';
import { Clock, RotateCcw } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { api } from '../services/api';

export function OrderHistoryPage({ onNavigate, onTrackOrder }) {
  const { token, setCart } = useAuth();
  const { notify } = useToast();
  const [orders, setOrders] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!token) return;
    setLoading(true);
    api
      .getOrders(token)
      .then(setOrders)
      .catch((err) => setError(err instanceof Error ? err.message : 'Unable to fetch orders.'))
      .finally(() => setLoading(false));
  }, [token]);

  const handleReorder = async (order) => {
    if (!token) return;
    try {
      let lastCart = null;
      for (const item of order.items) {
        lastCart = await api.addToCart(token, item.dish_id, item.quantity, true);
      }
      if (lastCart) setCart(lastCart);
      notify(`Re-added items from ${order.restaurant_name}. Review before ordering.`, 'success');
      onNavigate('cart');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not reorder items.', 'error');
    }
  };

  if (!token) {
    return (
      <main className="mx-auto max-w-xl px-4 py-20 text-center">
        <p className="text-sm text-stone-600 dark:text-stone-400">Sign in to view order history.</p>
        <button
          onClick={() => onNavigate('login')}
          className="mt-4 rounded-xl bg-orange-600 px-5 py-2.5 text-sm font-semibold text-white cursor-pointer"
        >
          Sign in
        </button>
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-4xl px-4 py-10 sm:px-6">
      <h1 className="font-display text-3xl font-bold text-stone-900 dark:text-stone-100">
        Order History
      </h1>
      <p className="mt-1 text-sm text-stone-600 dark:text-stone-400">
        Persistent simulated orders isolated strictly to your account.
      </p>

      {loading ? (
        <div className="mt-6 space-y-3">
          {Array.from({ length: 3 }).map((_, idx) => (
            <div key={idx} className="h-24 animate-pulse rounded-2xl bg-stone-200/70 dark:bg-stone-800/50" />
          ))}
        </div>
      ) : error ? (
        <div className="mt-6 rounded-2xl border border-red-200 bg-red-50 p-5 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
          {error}
        </div>
      ) : orders.length === 0 ? (
        <div className="mt-8 rounded-2xl border border-stone-200 bg-white p-12 text-center dark:border-stone-800 dark:bg-[#171513]">
          <Clock className="mx-auto h-9 w-9 text-stone-300 dark:text-stone-700" />
          <p className="mt-3 font-display text-lg font-semibold text-stone-900 dark:text-stone-100">
            No simulated orders yet
          </p>
          <button
            onClick={() => onNavigate('chat')}
            className="mt-4 rounded-xl bg-orange-600 px-4 py-2 text-sm font-medium text-white cursor-pointer"
          >
            Place your first order with Genie
          </button>
        </div>
      ) : (
        <div className="mt-6 space-y-4">
          {orders.map((order) => (
            <div
              key={order.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-stone-200 bg-white p-5 dark:border-stone-800 dark:bg-[#171513]"
            >
              <div>
                <p className="font-mono text-xs text-stone-500 dark:text-stone-400">
                  {order.id} · {order.status} · {ist(order.placed_at)} IST · Simulated
                </p>
                <h2 className="mt-0.5 font-display text-lg font-semibold text-stone-900 dark:text-stone-100">
                  {order.restaurant_name}
                </h2>
                <p className="mt-1 text-xs text-stone-600 dark:text-stone-400">
                  {order.items.map((i) => `${i.quantity}× ${i.dish_name}`).join(', ')}
                </p>
              </div>
              <div className="flex items-center gap-3">
                <span className="font-mono text-sm font-semibold tabular-nums">
                  {inr(order.total)}
                </span>
                <button
                  onClick={() => handleReorder(order)}
                  className="inline-flex items-center gap-1 rounded-lg border border-stone-200 px-3 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-100 dark:border-stone-700 dark:text-stone-300 dark:hover:bg-stone-800 cursor-pointer"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  Reorder
                </button>
                <button
                  onClick={() => onTrackOrder(order.id)}
                  className="rounded-lg bg-stone-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-orange-600 dark:bg-stone-100 dark:text-stone-900 cursor-pointer"
                >
                  Track
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </main>
  );
}
