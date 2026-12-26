import { inr } from '../format';
import { Minus, Plus, ShoppingBag, Trash2 } from 'lucide-react';

export function CartSidebar({
  cart,
  busy = false,
  onUpdateQty,
  onRemove,
  onPreview,
  onClear,
}) {
  const hasItems = Boolean(cart && cart.items.length > 0);
  const budgetRatio =
    cart && cart.budget_limit ? Math.min(100, (cart.total / cart.budget_limit) * 100) : null;

  return (
    <aside className="flex h-full flex-col border-l border-stone-200 bg-white dark:border-stone-800 dark:bg-[#161412]">
      <div className="flex items-center justify-between border-b border-stone-200 px-4 py-3 dark:border-stone-800">
        <div className="flex items-center gap-2">
          <ShoppingBag className="h-4 w-4 text-orange-600" />
          <h3 className="font-display text-sm font-semibold text-stone-900 dark:text-stone-100">
            Live Cart
          </h3>
          {hasItems && (
            <span className="font-mono text-xs text-stone-500 tabular-nums">
              · {cart.item_count}
            </span>
          )}
        </div>
        {hasItems && onClear && (
          <button
            type="button"
            disabled={busy}
            onClick={onClear}
            className="text-xs font-medium text-stone-500 hover:text-red-600 dark:text-stone-400 cursor-pointer"
          >
            Clear
          </button>
        )}
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-3">
        {!hasItems ? (
          <div className="flex h-full flex-col items-center justify-center py-12 text-center">
            <ShoppingBag className="h-8 w-8 text-stone-300 dark:text-stone-700" />
            <p className="mt-3 text-sm font-medium text-stone-700 dark:text-stone-300">
              Your cart is empty
            </p>
            <p className="mt-1 max-w-[200px] text-xs text-stone-500 dark:text-stone-400">
              Ask Genie to search safe dishes or add items from Discover.
            </p>
          </div>
        ) : (
          <>
            <p className="text-xs font-medium text-stone-500 dark:text-stone-400">
              {cart.restaurant_name}
              {cart.estimated_eta_minutes ? ` · ${cart.estimated_eta_minutes}m ETA` : ''}
            </p>
            <div className="mt-3 divide-y divide-stone-100 dark:divide-stone-800/70">
              {cart.items.map((item) => (
                <div key={item.dish_id} className="py-2.5">
                  <div className="flex items-start justify-between gap-2">
                    <p className="text-sm font-medium text-stone-900 dark:text-stone-100">
                      {item.dish_name}<span className="block text-xs font-normal">{item.veg_type} · {inr(item.unit_price)} each</span>
                    </p>
                    <span className="font-mono text-sm text-stone-900 tabular-nums dark:text-stone-100">
                      {inr(item.line_total)}
                    </span>
                  </div>
                  <div className="mt-1.5 flex items-center justify-between">
                    <div className="inline-flex items-center rounded-lg border border-stone-200 dark:border-stone-700">
                      <button
                        type="button"
                        disabled={busy || item.quantity <= 1}
                        onClick={() => onUpdateQty(item.dish_id, item.quantity - 1)}
                        aria-label="Decrease quantity"
                        className="p-1 text-stone-600 hover:bg-stone-100 disabled:opacity-40 dark:text-stone-300 dark:hover:bg-stone-800 cursor-pointer"
                      >
                        <Minus className="h-3 w-3" />
                      </button>
                      <span className="px-2 font-mono text-xs tabular-nums">{item.quantity}</span>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => onUpdateQty(item.dish_id, item.quantity + 1)}
                        aria-label="Increase quantity"
                        className="p-1 text-stone-600 hover:bg-stone-100 disabled:opacity-40 dark:text-stone-300 dark:hover:bg-stone-800 cursor-pointer"
                      >
                        <Plus className="h-3 w-3" />
                      </button>
                    </div>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onRemove(item.dish_id)}
                      aria-label={`Remove ${item.dish_name}<span className="block text-xs font-normal">{item.veg_type} · {inr(item.unit_price)} each</span>`}
                      className="text-stone-400 hover:text-red-600 cursor-pointer"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </div>

      {hasItems && cart && (
        <div className="border-t border-stone-200 p-4 dark:border-stone-800">
          {budgetRatio !== null && cart.budget_limit && (
            <div className="mb-3">
              <div className="flex justify-between text-xs text-stone-500 dark:text-stone-400">
                <span>{cart.within_budget ? "Remaining" : "Over by"} {inr(Math.abs(cart.budget_limit - cart.total))}</span>
                <span className={`font-mono tabular-nums ${cart.within_budget ? '' : 'text-red-600 font-medium'}`}>
                  {inr(cart.total)} / {inr(cart.budget_limit)}
                </span>
              </div>
              <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-stone-200 dark:bg-stone-800">
                <div
                  className={`h-full transition-all ${
                    cart.within_budget ? 'bg-green-600' : 'bg-red-600'
                  }`}
                  style={{ width: `${budgetRatio}%` }}
                />
              </div>
            </div>
          )}

          <div className="space-y-1 text-xs text-stone-600 dark:text-stone-400">
            <div className="flex justify-between">
              <span>Subtotal</span>
              <span className="font-mono tabular-nums">{inr(cart.subtotal)}</span>
            </div>
            <div className="flex justify-between">
              <span>Delivery</span><span>{inr(cart.delivery_fee)}</span></div>
            <div className="flex justify-between"><span>GST</span>
              <span className="font-mono tabular-nums">
                {inr(cart.taxes)}
              </span>
            </div>
            <div className="flex justify-between pt-1.5 text-sm font-semibold text-stone-900 dark:text-stone-100">
              <span>Total</span>
              <span className="font-mono tabular-nums">{inr(cart.total)}</span>
            </div>
          </div>

          {cart.requires_high_value_confirm && (
            <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">
              Above ₹2,000: second confirmation required at checkout.
            </p>
          )}

          <button
            type="button"
            disabled={busy || !cart.within_budget}
            onClick={onPreview}
            className="mt-3 w-full rounded-xl bg-orange-600 px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-orange-700 disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer"
          >
            Preview Simulated Order
          </button>
        </div>
      )}
    </aside>
  );
}
