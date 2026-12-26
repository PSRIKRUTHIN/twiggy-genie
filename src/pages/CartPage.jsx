import { inr } from '../format';
import { Minus, Plus, ShoppingBag, Trash2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { OrderPreviewCard } from '../components/OrderPreviewCard';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { api } from '../services/api';

export function CartPage({ onNavigate, onTrackOrder }) {
  const { token, cart, setCart, refreshCart } = useAuth();
  const { notify } = useToast();
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    refreshCart();
  }, [refreshCart]);

  if (!token) {
    return (
      <main className="mx-auto max-w-xl px-4 py-20 text-center">
        <p className="text-sm text-stone-600 dark:text-stone-400">Sign in to view your cart.</p>
        <button
          onClick={() => onNavigate('login')}
          className="mt-4 rounded-xl bg-orange-600 px-5 py-2.5 text-sm font-semibold text-white cursor-pointer"
        >
          Sign in
        </button>
      </main>
    );
  }

  const hasItems = Boolean(cart && cart.items.length > 0);

  const handleUpdate = async (dishId, qty) => {
    setBusy(true);
    try {
      const updated = await api.updateCartItem(token, dishId, qty);
      setCart(updated);
      setPreview(null);
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Unable to update cart.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleRemove = async (dishId) => {
    setBusy(true);
    try {
      const updated = await api.removeCartItem(token, dishId);
      setCart(updated);
      setPreview(null);
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Unable to remove item.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handlePreview = async () => {
    setBusy(true);
    try {
      const pv = await api.previewOrder(token);
      setPreview(pv || {});
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Preview blocked by guardrails.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmPlace = async (confirmationId, highValueConfirmed) => {
    setBusy(true);
    try {
      let hvToken = null;
      if (highValueConfirmed && preview) {
        const hv = await api.confirmHighValue(token, confirmationId, preview.total);
        hvToken = hv.high_value_confirmation_token;
      }
      const order = await api.placeOrder(token, confirmationId, hvToken);
      setPreview(null);
      await refreshCart();
      notify(`Simulated order ${order.id} placed!`, 'success');
      onTrackOrder(order.id);
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to place order.', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-3xl px-4 py-10 sm:px-6">
      <h1 className="font-display text-3xl font-bold text-stone-900 dark:text-stone-100">
        Your Cart
      </h1>
      <p className="mt-1 text-sm text-stone-600 dark:text-stone-400">
        All orders placed through Twiggy Genie are simulated orders with persistent lifecycle tracking.
      </p>

      {!hasItems ? (
        <div className="mt-8 rounded-2xl border border-stone-200 bg-white p-12 text-center dark:border-stone-800 dark:bg-[#171513]">
          <ShoppingBag className="mx-auto h-10 w-10 text-stone-300 dark:text-stone-700" />
          <p className="mt-4 font-display text-lg font-semibold text-stone-900 dark:text-stone-100">
            Your cart is empty
          </p>
          <div className="mt-5 flex justify-center gap-3">
            <button
              onClick={() => onNavigate('chat')}
              className="rounded-xl bg-orange-600 px-4 py-2 text-sm font-medium text-white cursor-pointer"
            >
              Ask Genie
            </button>
            <button
              onClick={() => onNavigate('restaurants')}
              className="rounded-xl border border-stone-300 px-4 py-2 text-sm font-medium text-stone-800 dark:border-stone-700 dark:text-stone-200 cursor-pointer"
            >
              Discover Menus
            </button>
          </div>
        </div>
      ) : (
        cart && (
          <div className="mt-6 space-y-5">
            <div className="rounded-2xl border border-stone-200 bg-white p-5 dark:border-stone-800 dark:bg-[#171513]">
              <div className="flex items-center justify-between border-b border-stone-200 pb-3 dark:border-stone-800">
                <div>
                  <h2 className="font-display text-lg font-semibold text-stone-900 dark:text-stone-100">
                    {cart.restaurant_name}
                  </h2>
                  <p className="text-xs text-stone-500 tabular-nums dark:text-stone-400">
                    {cart.estimated_eta_minutes} min ETA · {cart.distance_km} km
                  </p>
                </div>
                <span className="font-mono text-xs text-stone-500">v{cart.version}</span>
              </div>

              <div className="divide-y divide-stone-100 dark:divide-stone-800">
                {cart.items.map((item) => (
                  <div key={item.dish_id} className="flex items-center justify-between gap-4 py-3">
                    <div>
                      <p className="text-sm font-medium text-stone-900 dark:text-stone-100">
                        {item.dish_name}
                      </p>
                      <p className="text-xs text-stone-500 dark:text-stone-400">
                        {inr(item.unit_price)} · {item.veg_type}
                        {item.allergens.length > 0 ? ` · ${item.allergens.join(', ')}` : ''}
                      </p>
                    </div>
                    <div className="flex items-center gap-3">
                      <div className="inline-flex items-center rounded-lg border border-stone-200 dark:border-stone-700">
                        <button
                          disabled={busy || item.quantity <= 1}
                          onClick={() => handleUpdate(item.dish_id, item.quantity - 1)}
                          className="p-1.5 text-stone-600 disabled:opacity-40 dark:text-stone-300 cursor-pointer"
                        >
                          <Minus className="h-3.5 w-3.5" />
                        </button>
                        <span className="px-2.5 font-mono text-xs tabular-nums">
                          {item.quantity}
                        </span>
                        <button
                          disabled={busy}
                          onClick={() => handleUpdate(item.dish_id, item.quantity + 1)}
                          className="p-1.5 text-stone-600 dark:text-stone-300 cursor-pointer"
                        >
                          <Plus className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <span className="w-16 text-right font-mono text-sm tabular-nums">
                        {inr(item.line_total)}
                      </span>
                      <button
                        disabled={busy}
                        onClick={() => handleRemove(item.dish_id)}
                        className="text-stone-400 hover:text-red-600 cursor-pointer"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>

              <div className="mt-4 space-y-1.5 border-t border-stone-200 pt-3 text-sm dark:border-stone-800">
                <div className="flex justify-between text-stone-600 dark:text-stone-400">
                  <span>Subtotal</span>
                  <span className="font-mono tabular-nums">{inr(cart.subtotal)}</span>
                </div>
                <div className="flex justify-between text-stone-600 dark:text-stone-400">
                  <span>Delivery fee</span>
                  <span className="font-mono tabular-nums">
                    {cart.delivery_fee === 0 ? 'Free' : `${inr(cart.delivery_fee)}`}
                  </span>
                </div>
                <div className="flex justify-between text-stone-600 dark:text-stone-400">
                  <span>Taxes (5% GST)</span>
                  <span className="font-mono tabular-nums">{inr(cart.taxes)}</span>
                </div>
                <div className="flex justify-between pt-2 text-base font-bold text-stone-900 dark:text-stone-100">
                  <span>Total</span>
                  <span className="font-mono tabular-nums">{inr(cart.total)}</span>
                </div>
              </div>

              {cart.budget_limit != null && <div className="mt-4 text-sm">
                <progress aria-label="Budget used" className="w-full accent-orange-600" max={cart.budget_limit} value={Math.min(cart.total,cart.budget_limit)}/>
                <p>{cart.within_budget?'Remaining':'Reduce your cart by'} {inr(Math.abs(cart.budget_limit-cart.total))}</p>
              </div>}
              {cart.requires_high_value_confirm && <p>Orders above ₹2,000 need a second confirmation.</p>}
              <button disabled={busy} className="mt-3 text-red-700 dark:text-red-300" onClick={async()=>{
                if(!window.confirm('Remove every item from your cart?'))return;
                setBusy(true);
                try {setCart(await api.clearCart(token));setPreview(null);}
                catch(e){notify(e.message,'error');}finally{setBusy(false);}
              }}>Clear cart</button>
              {!preview && (
                <button
                  disabled={busy}
                  onClick={handlePreview}
                  className="mt-5 w-full rounded-xl bg-orange-600 px-4 py-3 text-sm font-semibold text-white hover:bg-orange-700 disabled:opacity-50 cursor-pointer"
                >
                  {busy ? 'Validating safety rules…' : 'Review order'}
                </button>
              )}
            </div>

            {preview && (
              <OrderPreviewCard
                source="cart"
                onRegenerate={handlePreview}
                cartVersion={cart?.version}
                preview={preview}
                busy={busy}
                onConfirmPlace={handleConfirmPlace}
                onCancel={() => setPreview(null)}
              />
            )}
          </div>
        )
      )}
    </main>
  );
}
