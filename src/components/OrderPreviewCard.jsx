import { inr } from '../format';
import { AlertTriangle, CheckCircle2, Clock, ShieldCheck } from 'lucide-react';
import { useEffect, useState } from 'react';
import { RenderBoundary } from './RenderBoundary';
import { checkoutKey, previewState } from '../confirmation';

function Recovery({ status, busy, onRegenerate }) {
  return (
    <div className="mt-3 rounded-xl border p-4 text-sm" role="status">
      {status === 'Expired' ? 'This preview has expired.' : 'This preview is incomplete or no longer valid.'}
      {' '}Review the current cart and total before placing your order.
      <button type="button" className="block mt-2 font-semibold text-orange-600"
        disabled={busy || !onRegenerate} onClick={onRegenerate}>Generate New Preview</button>
    </div>
  );
}

export function OrderPreviewCard(props) {
  const key = checkoutKey(props.preview, props.cartVersion, props.source);
  return (
    <RenderBoundary key={key} fallback={<Recovery {...props} />}>
      <PreviewDetails {...props} />
    </RenderBoundary>
  );
}

function PreviewDetails({
  source,
  onRegenerate,
  preview,
  busy = false,
  cartVersion,
  confirming = false,
  onConfirmPlace,
  onCancel,
}) {
  const [highValueStepAck, setHighValueStepAck] = useState(false);

  const [now, setNow] = useState(Date.now);
  const { status, seconds, enabled } = previewState(preview, cartVersion, now);
  useEffect(() => {
    if (!enabled) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [enabled, preview?.expires_at]);

  if (status === 'Order placed' || status === 'Cancelled') {
    return <p role="status">{status}</p>;
  }
  if (!checkoutKey(preview, cartVersion, source, now) || typeof onConfirmPlace !== 'function') {
    return <Recovery status={status} busy={busy} onRegenerate={onRegenerate} />;
  }
  const needsSecond = preview.requires_high_value_confirm;

  return (
    <div className="mt-3 rounded-2xl border border-stone-200 bg-white p-4 dark:border-stone-800 dark:bg-stone-900">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-stone-200 pb-3 dark:border-stone-800">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-orange-600">
            Simulated Order Preview
          </p>
          <h4 className="mt-0.5 font-display text-base font-semibold text-stone-900 dark:text-stone-100">
            {preview.restaurant_name}
          </h4>
          <p className="text-xs text-stone-500 dark:text-stone-400">
            {preview.delivery_address} · {preview.city} · {preview.estimated_eta_minutes} min ETA
          </p>
        </div>
        <span className="flex items-center gap-1 font-mono text-xs text-stone-500 dark:text-stone-400">
          <Clock className="h-3.5 w-3.5" />
          <span role="status">{confirming && enabled ? 'Confirmed' : status}</span>
          {enabled && <span>{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}</span>}
        </span>
      </div>

      {/* Itemized lines */}
      <div className="divide-y divide-stone-100 py-2 dark:divide-stone-800/70">
        {preview.items.map((item) => (
          <div key={item.dish_id} className="flex items-center justify-between py-1.5 text-sm">
            <span className="text-stone-800 dark:text-stone-200">
              <span className="font-mono text-xs text-stone-500">{item.quantity}×</span>{' '}
              {item.dish_name}
            </span>
            <span className="font-mono text-stone-900 tabular-nums dark:text-stone-100">
              {inr(item.line_total)}
            </span>
          </div>
        ))}
      </div>

      {/* Totals */}
      <div className="space-y-1 border-t border-stone-200 pt-2.5 text-xs text-stone-600 dark:border-stone-800 dark:text-stone-400">
        <div className="flex justify-between">
          <span>Subtotal</span>
          <span className="font-mono tabular-nums">{inr(preview.subtotal)}</span>
        </div>
        <div className="flex justify-between">
          <span>Delivery ({preview.distance_km} km)</span>
          <span className="font-mono tabular-nums">
            {preview.delivery_fee === 0 ? 'Free' : `${inr(preview.delivery_fee)}`}
          </span>
        </div>
        <div className="flex justify-between">
          <span>Taxes (5% GST)</span>
          <span className="font-mono tabular-nums">{inr(preview.taxes)}</span>
        </div>
        <div className="flex justify-between pt-1.5 text-sm font-semibold text-stone-900 dark:text-stone-100">
          <span>Total payable</span>
          <span className="font-mono tabular-nums">{inr(preview.total)}</span>
        </div>
      </div>

      {preview.budget_limit != null && <p className="mt-2 text-xs">
        {inr(preview.budget_limit - preview.total)} remaining of {inr(preview.budget_limit)}
      </p>}
      {/* Guardrail summary */}
      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl bg-green-50 px-3 py-2 text-xs text-green-800 dark:bg-green-950/30 dark:text-green-300">
        <span className="flex items-center gap-1 font-medium">
          <ShieldCheck className="h-3.5 w-3.5" />
          Safety verified
        </span>
        <span>Diet: {preview.safety_checks.diet_verified}</span>
        <span>·</span>
        <span>
          Allergens checked:{' '}
          {preview.safety_checks.allergens_checked.length > 0
            ? preview.safety_checks.allergens_checked.join(', ')
            : 'none'}
        </span>
      </div>

      {/* High-Value Second Confirmation Gate (> ₹2,000) */}
      {needsSecond && (
        <label className="mt-3 flex cursor-pointer items-start gap-2.5 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
          <input
            type="checkbox"
            disabled={busy || !enabled}
            checked={highValueStepAck}
            onChange={(e) => setHighValueStepAck(e.target.checked)}
            className="mt-0.5 h-4 w-4 accent-orange-600"
          />
          <span>
            <strong className="flex items-center gap-1">
              <AlertTriangle className="h-3.5 w-3.5" />
              Second confirmation required (above {inr(preview.high_value_threshold_inr)})
            </strong>
            I explicitly confirm placing this high-value simulated order for {inr(preview.total)}.
          </span>
        </label>
      )}

      {/* Actions */}
      <div className="mt-3.5 flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={busy || !enabled || (needsSecond && !highValueStepAck)}
          onClick={() => {
            const key = checkoutKey(preview, cartVersion, source);
            if (key && !busy && (!needsSecond || highValueStepAck)) {
              onConfirmPlace(key, needsSecond && highValueStepAck);
            }
          }}
          className="flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-orange-600 px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-orange-700 disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer"
        >
          <CheckCircle2 className="h-4 w-4" />
          {!enabled ? status : confirming ? 'Placing order…' : 'Confirm & Place Simulated Order'}
        </button>
        {onCancel && (
          <button
            type="button"
            disabled={busy || (!enabled && Boolean(preview.preview_ref))}
            onClick={onCancel}
            className="rounded-xl border border-stone-200 px-3.5 py-2.5 text-sm font-medium text-stone-700 hover:bg-stone-100 dark:border-stone-700 dark:text-stone-300 dark:hover:bg-stone-800 cursor-pointer"
          >
            Cancel
          </button>
        )}
      </div>
    </div>
  );
}
