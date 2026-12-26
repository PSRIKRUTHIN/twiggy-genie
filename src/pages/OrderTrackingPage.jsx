import { inr } from '../format';
import { Countdown } from '../components/Countdown';
import { ArrowLeft, XCircle } from 'lucide-react';
import { useEffect, useState } from 'react';
import { OrderTimeline } from '../components/OrderTimeline';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { api, subscribeOrderStreamSSE } from '../services/api';

export function OrderTrackingPage({ orderId, onNavigate }) {
  const { token } = useAuth();
  const { notify } = useToast();
  const [order, setOrder] = useState(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!token || !orderId) return;
    let current = true;
    let streamed = false;
    setLoading(true);
    setError(null);
    api
      .getOrder(token, orderId)
      .then(data => { if (current && !streamed) setOrder(data); })
      .catch((err) => current && !streamed && setError(err instanceof Error ? err.message : 'Unable to load order.'))
      .finally(() => current && setLoading(false));

    // Subscribe to real-time SSE order lifecycle updates
    const unsubscribe = subscribeOrderStreamSSE(token, orderId, (nextOrder) => {
      streamed = true;
      setError(null);
      setLoading(false);
      setOrder(nextOrder);
    });
    return () => { current = false; unsubscribe(); };
  }, [token, orderId]);

  const handleCancel = async () => {
    if (!token || !order) return;
    setBusy(true);
    try {
      const updated = await api.cancelOrder(token, order.id, 'Cancelled from tracking view');
      setOrder(updated);
      notify(`Order ${order.id} cancelled.`, 'info');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Unable to cancel order.', 'error');
    } finally {
      setBusy(false);
    }
  };

  if (!orderId) {
    return (
      <main className="mx-auto max-w-xl px-4 py-16 text-center">
        <p className="text-sm text-stone-600 dark:text-stone-400">Select an order to track.</p>
        <button
          onClick={() => onNavigate('history')}
          className="mt-4 rounded-xl bg-orange-600 px-4 py-2 text-sm font-medium text-white cursor-pointer"
        >
          View Order History
        </button>
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-2xl px-4 py-8 sm:px-6">
      <button
        onClick={() => onNavigate('history')}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-stone-600 hover:text-stone-900 dark:text-stone-400 cursor-pointer"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to Orders
      </button>

      {loading ? (
        <div className="mt-6 h-64 animate-pulse rounded-2xl bg-stone-200/70 dark:bg-stone-800/50" />
      ) : error ? (
        <div className="mt-6 rounded-2xl border border-red-200 bg-red-50 p-6 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
          {error}
        </div>
      ) : order ? (
        <div className="mt-5 rounded-3xl border border-stone-200 bg-white p-6 dark:border-stone-800 dark:bg-[#171513]">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-stone-200 pb-4 dark:border-stone-800">
            <div>
              <p className="font-mono text-xs font-semibold uppercase tracking-wide text-orange-600">
                Simulated Order · {order.id}
              </p>
              <h1 className="mt-1 font-display text-2xl font-bold text-stone-900 dark:text-stone-100">
                {order.restaurant_name}
              </h1>
              <p className="mt-1 text-xs text-stone-500 dark:text-stone-400">
                Delivering to {order.delivery_address} · Original estimate {order.estimated_eta_minutes} min <Countdown order={order} />
              </p>
            </div>
            <span className="font-mono text-sm font-semibold text-stone-900 tabular-nums dark:text-stone-100">
              {inr(order.total)}
            </span>
          </div>

          <div className="mt-6">
            <h2 className="mb-4 text-xs font-semibold uppercase tracking-wider text-stone-500 dark:text-stone-400">
              Live Progress (SSE)
            </h2>
            <OrderTimeline order={order} />
          </div>

          <div className="mt-6 border-t border-stone-200 pt-4 dark:border-stone-800">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-stone-500 dark:text-stone-400">
              Items
            </h3>
            <ul className="mt-2 space-y-1 text-sm text-stone-700 dark:text-stone-300">
              {order.items.map((it) => (
                <li key={`${it.dish_id}-${it.dish_name}`} className="flex justify-between">
                  <span>
                    {it.quantity}× {it.dish_name}
                  </span>
                  <span className="font-mono tabular-nums">{inr(it.line_total)}</span>
                </li>
              ))}
            </ul>
          </div>

          {order.can_cancel && (
            <button
              disabled={busy}
              onClick={handleCancel}
              className="mt-6 inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-red-300 px-4 py-2.5 text-sm font-medium text-red-700 hover:bg-red-50 dark:border-red-900 dark:text-red-400 dark:hover:bg-red-950/30 cursor-pointer"
            >
              <XCircle className="h-4 w-4" />
              {busy ? 'Cancelling…' : 'Cancel Simulated Order'}
            </button>
          )}
        </div>
      ) : null}
    </main>
  );
}
