import { Check, ChefHat, Clock, PackageCheck, Truck, XCircle } from 'lucide-react';

const LABELS = {
  PLACED: 'Order Placed',
  ACCEPTED: 'Accepted',
  PREPARING: 'Preparing',
  OUT_FOR_DELIVERY: 'Out for Delivery',
  DELIVERED: 'Delivered',
  CANCELLED: 'Cancelled',
};

const ICONS = {
  PLACED: Clock,
  ACCEPTED: Check,
  PREPARING: ChefHat,
  OUT_FOR_DELIVERY: Truck,
  DELIVERED: PackageCheck,
  CANCELLED: XCircle,
};

export function OrderTimeline({ order }) {
  return (
    <div className="space-y-3">
      {order.timeline.map((step, idx) => {
        const Icon = ICONS[step.status] || Clock;
        const isCancelled = step.status === 'CANCELLED';
        const isLast = idx === order.timeline.length - 1;
        return (
          <div key={step.status} className="flex gap-3">
            <div className="flex flex-col items-center">
              <div
                className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full border ${
                  isCancelled
                    ? 'border-red-500 bg-red-50 text-red-600 dark:bg-red-950/40 dark:text-red-400'
                    : step.completed
                    ? 'border-green-600 bg-green-600 text-white'
                    : step.active
                    ? 'border-orange-600 bg-orange-50 text-orange-600 dark:bg-orange-950/40 dark:text-orange-400'
                    : 'border-stone-200 bg-stone-50 text-stone-400 dark:border-stone-800 dark:bg-stone-900 dark:text-stone-600'
                }`}
              >
                <Icon className="h-4 w-4" />
              </div>
              {!isLast && (
                <div
                  className={`my-1 w-px flex-1 min-h-4 ${
                    step.completed ? 'bg-green-600' : 'bg-stone-200 dark:bg-stone-800'
                  }`}
                />
              )}
            </div>
            <div className="pb-3 pt-1">
              <p
                className={`text-sm font-medium ${
                  step.active || step.completed
                    ? 'text-stone-900 dark:text-stone-100'
                    : 'text-stone-400 dark:text-stone-600'
                }`}
              >
                {LABELS[step.status]}
              </p>
              {step.timestamp && (
                <p className="font-mono text-xs text-stone-500 tabular-nums dark:text-stone-400">
                  {new Date(step.timestamp).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata',
                    hour: '2-digit',
                    minute: '2-digit',
                    second: '2-digit',
                  })}
                </p>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
