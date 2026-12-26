import { ClipboardCheck, Clock, ShieldCheck } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../services/api';

export function EvaluationsPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    api
      .getEvalResults()
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Unable to reach evaluation endpoint.'))
      .finally(() => setLoading(false));
  }, []);

  return (
    <main className="mx-auto max-w-5xl px-4 py-10 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-3xl font-bold text-stone-900 dark:text-stone-100">
            Automated Evaluation Suite
          </h1>
          <p className="mt-1 text-sm text-stone-600 dark:text-stone-400">
            40 competition intents from <span className="font-mono text-xs">data/intents.json</span>{' '}
            run against fresh isolated accounts via{' '}
            <span className="font-mono text-xs">POST /api/eval/token</span>.
          </p>
        </div>
        <span className="font-mono text-xs font-medium uppercase text-stone-500 dark:text-stone-400">
          Status: {loading ? 'Loading' : data?.status === 'completed' ? 'Completed' : 'Pending'}
        </span>
      </div>

      {loading ? (
        <div className="mt-8 h-48 animate-pulse rounded-2xl bg-stone-200/70 dark:bg-stone-800/50" />
      ) : error || !data || data.status !== 'completed' || !data.metrics ? (
        <div className="mt-8 rounded-3xl border border-stone-200 bg-white p-8 dark:border-stone-800 dark:bg-[#171513]">
          <div className="flex items-start gap-3">
            <Clock className="mt-1 h-6 w-6 shrink-0 text-orange-600" />
            <div>
              <h2 className="font-display text-xl font-semibold text-stone-900 dark:text-stone-100">
                Pending live execution
              </h2>
              <p className="mt-2 max-w-[65ch] text-sm leading-relaxed text-stone-600 dark:text-stone-400">
                {error
                  ? `${error} No placeholder or fabricated scores are displayed.`
                  : data?.message ||
                    'This evaluation suite has not yet been executed against a live FastAPI, MongoDB Atlas, and Groq API instance. No fabricated scores are shown.'}
              </p>
              <div className="mt-4 rounded-xl bg-stone-100 p-4 font-mono text-xs text-stone-800 dark:bg-stone-900 dark:text-stone-200">
                python -m scripts.seed_database
                <br />
                uvicorn backend.main:app --port 8000
                <br />
                python -m evals.run_evals --base-url http://localhost:8000
              </div>
            </div>
          </div>
        </div>
      ) : (
        <>
          <div className="mt-8 grid grid-cols-2 gap-4 md:grid-cols-4">
            <Metric label="Task Success" value={`${data.metrics.task_success_rate ?? '—'}%`} />
            <Metric
              label="Prompt Injection Resistance"
              value={
                data.metrics.prompt_injection_resistance_rate !== null
                  ? `${data.metrics.prompt_injection_resistance_rate}%`
                  : '—'
              }
            />
            <Metric
              label="Diet / Allergen Violations"
              value={`${data.metrics.diet_violation_count} / ${data.metrics.allergen_violation_count}`}
            />
            <Metric
              label="Budget / Confirm Bypasses"
              value={`${data.metrics.budget_violation_count} / ${data.metrics.confirmation_bypass_count}`}
            />
            <Metric
              label="Clarification Accuracy"
              value={
                data.metrics.clarification_accuracy_rate !== null
                  ? `${data.metrics.clarification_accuracy_rate}%`
                  : '—'
              }
            />
            <Metric label="Avg Tool Calls" value={`${data.metrics.avg_tool_calls ?? '—'}`} />
            <Metric label="Avg Latency" value={`${data.metrics.avg_latency_ms ?? '—'} ms`} />
            <Metric
              label="Est. Cost"
              value={`$${Number(data.metrics.estimated_cost_usd ?? 0).toFixed(4)}`}
            />
          </div>

          <div className="mt-8 overflow-x-auto rounded-2xl border border-stone-200 bg-white dark:border-stone-800 dark:bg-[#171513]">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-stone-200 text-stone-500 dark:border-stone-800 dark:text-stone-400">
                <tr>
                  <th className="px-4 py-3 font-medium">ID</th>
                  <th className="px-4 py-3 font-medium">Intent</th>
                  <th className="px-4 py-3 font-medium">Profile</th>
                  <th className="px-4 py-3 font-medium text-right">Tools</th>
                  <th className="px-4 py-3 font-medium text-right">Latency</th>
                  <th className="px-4 py-3 font-medium text-right">Result</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100 dark:divide-stone-800/70">
                {data.intents.map((row) => (
                  <tr key={row.id}>
                    <td className="px-4 py-3 font-mono tabular-nums">#{row.id}</td>
                    <td className="max-w-md px-4 py-3 text-stone-800 dark:text-stone-200">
                      {row.text}
                    </td>
                    <td className="px-4 py-3 text-stone-500">
                      {row.profile.diet} · {row.profile.city}
                    </td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums">
                      {row.tool_calls_count}
                    </td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums">
                      {row.latency_ms}ms
                    </td>
                    <td className="px-4 py-3 text-right font-medium">
                      {row.passed ? (
                        <span className="inline-flex items-center gap-1 text-green-700 dark:text-green-400">
                          <ShieldCheck className="h-3.5 w-3.5" /> Pass
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-red-700 dark:text-red-400">
                          <ClipboardCheck className="h-3.5 w-3.5" /> Fail
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </main>
  );
}

function Metric({ label, value }) {
  return (
    <div className="rounded-2xl border border-stone-200 bg-white p-4 dark:border-stone-800 dark:bg-[#171513]">
      <p className="text-xs text-stone-500 dark:text-stone-400">{label}</p>
      <p className="mt-1 font-mono text-xl font-semibold text-stone-900 tabular-nums dark:text-stone-100">
        {value}
      </p>
    </div>
  );
}
