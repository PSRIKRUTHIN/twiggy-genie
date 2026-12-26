import { AlertTriangle, CheckCircle2, Info, X } from 'lucide-react';
import { useToast } from '../hooks/useToast';

export function ToastContainer() {
  const { toasts, dismiss } = useToast();
  if (toasts.length === 0) return null;

  return (
    <div className="pointer-events-none fixed right-4 top-20 z-50 flex w-[min(360px,calc(100vw-2rem))] flex-col gap-2">
      {toasts.slice(-2).map((toast) => {
        const Icon =
          toast.tone === 'success'
            ? CheckCircle2
            : toast.tone === 'error' || toast.tone === 'warning'
            ? AlertTriangle
            : Info;
        const toneClasses =
          toast.tone === 'success'
            ? 'border-green-200 bg-white text-stone-900 dark:border-green-900 dark:bg-stone-900 dark:text-stone-100'
            : toast.tone === 'error'
            ? 'border-red-200 bg-white text-stone-900 dark:border-red-900 dark:bg-stone-900 dark:text-stone-100'
            : toast.tone === 'warning'
            ? 'border-amber-200 bg-white text-stone-900 dark:border-amber-900 dark:bg-stone-900 dark:text-stone-100'
            : 'border-stone-200 bg-white text-stone-900 dark:border-stone-800 dark:bg-stone-900 dark:text-stone-100';
        const iconTone =
          toast.tone === 'success'
            ? 'text-green-600'
            : toast.tone === 'error'
            ? 'text-red-600'
            : toast.tone === 'warning'
            ? 'text-amber-600'
            : 'text-orange-600';

        return (
          <div
            key={toast.id}
            role="status"
            className={`flex items-start gap-2.5 rounded-xl border p-3 shadow-sm ${toneClasses}`}
          >
            <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${iconTone}`} />
            <p className="flex-1 text-sm leading-snug">{toast.message}</p>
            <button
              onClick={() => dismiss(toast.id)}
              aria-label="Dismiss notification"
              className="pointer-events-auto text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
