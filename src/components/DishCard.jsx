import { inr } from '../format';
import { Flame, Plus, ShieldAlert } from 'lucide-react';

export function DishCard({ dish, budget, busy = false, onAdd }) {
  const blocked = dish.safety_compatible === false;
  const vegColor =
    dish.veg_type === 'veg'
      ? 'text-green-700 dark:text-green-400'
      : dish.veg_type === 'egg'
      ? 'text-amber-700 dark:text-amber-400'
      : 'text-red-700 dark:text-red-400';

  return (
    <div
      className={`flex flex-col justify-between rounded-2xl border p-4 transition-colors ${
        blocked
          ? 'border-stone-200/80 bg-stone-100/70 opacity-75 dark:border-stone-800 dark:bg-stone-900/40'
          : 'border-stone-200 bg-white hover:border-stone-300 dark:border-stone-800 dark:bg-stone-900 dark:hover:border-stone-700'
      }`}
    >
      <div>
        <div className="flex items-start justify-between gap-2">
          <p className={`text-xs font-medium uppercase tracking-wide ${vegColor}`}>
            {dish.veg_type}
            {dish.jain_friendly ? ' · Jain' : ''}
          </p>
          <span className="font-mono text-xs text-stone-500 tabular-nums dark:text-stone-400">
            ★ {dish.rating.toFixed(1)}
          </span>
        </div>

        <h4 className="mt-1 font-display text-base font-semibold text-stone-900 dark:text-stone-100">
          {dish.name}
        </h4>

        <p className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-stone-500 dark:text-stone-400">
          <span className="inline-flex items-center gap-0.5 tabular-nums">
            <Flame className="h-3 w-3 text-orange-500" />
            Spice {dish.spice_level}/5
          </span>
          <span>·</span>
          <span className="tabular-nums">{dish.prep_minutes}m prep</span>
          {dish.eta_minutes !== undefined && (
            <>
              <span>·</span>
              <span className="tabular-nums">{dish.eta_minutes}m ETA</span>
            </>
          )}
        </p>

        {dish.allergens.length > 0 && (
          <p className="mt-1.5 text-xs text-stone-500 dark:text-stone-400">
            Contains: {dish.allergens.join(', ')}
          </p>
        )}

        {budget != null && dish.estimated_total > budget && <p className="mt-2 text-xs text-orange-700 dark:text-orange-300">Above your budget for one portion</p>}
        {blocked && dish.safety_reasons && dish.safety_reasons.length > 0 && (
          <p className="mt-2 flex items-start gap-1.5 text-xs text-red-700 dark:text-red-400">
            <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>{dish.safety_reasons[0]}</span>
          </p>
        )}
      </div>

      <div className="mt-4 flex items-center justify-between border-t border-stone-100 pt-3 dark:border-stone-800">
        <span className="font-mono text-base font-semibold text-stone-900 tabular-nums dark:text-stone-100">
          {inr(dish.price)}
          {dish.estimated_total != null && <small className="block text-xs">{inr(dish.estimated_total)} incl. fees</small>}
        </span>
        <button
          type="button"
          disabled={busy || blocked || dish.is_restaurant_open === false}
          onClick={() => onAdd(dish)}
          className="inline-flex items-center gap-1 rounded-lg bg-stone-900 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-orange-600 disabled:cursor-not-allowed disabled:bg-stone-300 dark:bg-stone-100 dark:text-stone-900 dark:hover:bg-orange-500 dark:hover:text-white dark:disabled:bg-stone-800 dark:disabled:text-stone-500 cursor-pointer"
        >
          <Plus className="h-3.5 w-3.5" />
          Add
        </button>
      </div>
    </div>
  );
}
