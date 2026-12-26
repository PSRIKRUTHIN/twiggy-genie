import { CheckCircle2, ChevronDown, ChevronRight, ShieldAlert, Terminal } from 'lucide-react';
import { useState } from 'react';

export function ToolTracePanel({ trace = [], usage }) {
  const [open, setOpen] = useState(false);
  if (!Array.isArray(trace) || (!usage && !trace.length)) return null;
  const mode = { llm: 'Groq', deterministic: 'Direct action', fallback: 'Groq unavailable' }[usage?.execution_mode];

  const blockedCount = trace.filter((t) => t.status !== 'ok').length;

  return (
    <div className="mt-2.5 rounded-xl border border-stone-200 bg-stone-50/80 dark:border-stone-800 dark:bg-stone-900/60">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs font-medium text-stone-600 hover:text-stone-900 dark:text-stone-400 dark:hover:text-stone-100 cursor-pointer"
      >
        <span className="flex items-center gap-2">
          <Terminal className="h-3.5 w-3.5 text-orange-600" />
          <span className="font-mono">
            {mode && <span>{mode} · </span>}
            {trace.length} MCP tool call{trace.length === 1 ? '' : 's'}
            {blockedCount > 0 ? ` · ${blockedCount} blocked` : ''}
          </span>
        </span>
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
      </button>

      {open && (
        <div className="divide-y divide-stone-200 border-t border-stone-200 dark:divide-stone-800 dark:border-stone-800">
          {usage?.llm_called && (
            <p className="px-3 py-2 text-xs">
              {usage.llm_call_count} model calls · {usage.inference_latency_ms} ms ·{' '}
              {Number.isFinite(usage.total_tokens) ? usage.total_tokens + ' tokens' : 'Token usage unavailable'}
            </p>
          )}
          {trace.map((entry, idx) => (
            <div key={`${entry.tool_name}-${idx}`} className="px-3 py-2 text-xs">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 font-mono font-medium text-stone-800 dark:text-stone-200">
                  {entry.status === 'ok' ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-green-600" />
                  ) : (
                    <ShieldAlert className="h-3.5 w-3.5 text-red-600" />
                  )}
                  {entry.tool_name}
                </div>
                <span className="font-mono text-stone-400 tabular-nums">{entry.duration_ms}ms</span>
              </div>
              <p className="mt-1 text-stone-600 dark:text-stone-400">{entry.summary}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
