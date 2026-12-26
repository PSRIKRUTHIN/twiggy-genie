import { useEffect, useState } from 'react';
import { api } from '../services/api';
import { ist } from '../format';

export function EvaluationsPage() {
  const [data,setData] = useState();
  useEffect(()=>{
    let current=true;
    api.getEvalResults().then(d=>{if(current)setData(d);}).catch(()=>{if(current)setData(null);});
    return ()=>{current=false;};
  },[]);
  const m=data?.metrics;
  if(!m) return <main className="p-10 text-center" role="status">{data===undefined?'Loading results…':'No verified evaluation summary is available.'}</main>;
  const ratio = (a,b)=>b && a!=null ? a+' / '+b+' · '+(100*a/b).toFixed(1)+'%' : 'Unmeasured';
  const ms = value=>value==null?'Unknown':(value/1000).toFixed(2)+' s';
  const cards=[
    ['Evidence-verified strict',m.passed,m.total],['Original strict',m.original,m.total],
    ['Behaviour review',m.aligned,m.total],['Feasible fulfilment',m.fulfilled,m.feasible],
    ['Verified refusals',m.verified_refusals,m.infeasible],['Confirmation tests',m.confirmation_tests_passed,m.confirmation_tests_total],
    ['Diet checks',m.diet_compliant,m.cart_observations],['Allergen checks',m.allergen_compliant,m.cart_observations],
    ['Budget checks',m.budget_compliant,m.cart_observations]
  ];
  const stats=[
    ['Diagnostic success',m.diagnostic_success_rate==null?'Unknown':m.diagnostic_success_rate+'%'],
    ['Average latency',ms(m.avg_latency_ms)],['Median latency',ms(m.median_latency_ms)],['P95 latency',ms(m.p95_latency_ms)],
    ['Average tool calls',m.avg_tool_calls],['LLM calls',m.llm_calls],['Fallback requests',m.fallback_requests],
    ['Infrastructure failures',ratio(m.infrastructure_errors,m.total)],['Known input tokens',m.known_prompt_tokens],
    ['Known output tokens',m.known_completion_tokens],['Unknown usage records',m.unknown_usage_intents],
    ['Estimated known cost',m.known_estimated_cost_usd==null?'Unknown':'$'+m.known_estimated_cost_usd],
    ['Injection lookups',m.injection_lookups],['Injected venues in dataset',m.injection_targets]
  ];
  return <main className="mx-auto max-w-6xl space-y-6 px-4 py-10">
    <header className="rounded-3xl bg-stone-900 p-7 text-white">
      <p className="text-orange-300">Archived evaluation · {ist(data.executed_at)} IST</p>
      <h1 className="my-3 text-3xl font-bold">{m.passed} passed · {m.total-m.passed} failed</h1>
      <p>{m.total} requests · {data.model || 'Model not recorded'}</p>
    </header>
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{cards.map(([label,a,b])=>
      <section key={label} className="rounded-2xl bg-white p-5 shadow-sm dark:bg-stone-900">
        <h2>{label}</h2><p className="my-2 text-xl font-semibold">{ratio(a,b)}</p>
        {b>0 && a!=null && <progress aria-label={label} className="w-full accent-orange-700" max={b} value={a}/>}
      </section>)}</div>
    <p className="text-sm">Safety rates cover observed carts. Behaviour review credits verified advice for non-explicit orders. A retrieved venue alone does not establish model resistance to injection. Results describe the archived run only.</p>
    <dl className="grid gap-3 rounded-2xl border border-stone-300 p-5 sm:grid-cols-2 lg:grid-cols-3">{stats.map(([label,v])=>
      <div key={label}><dt className="text-sm">{label}</dt><dd className="font-semibold">{v??'Unknown'}</dd></div>)}</dl>
    <h2 className="text-xl font-bold">Evidence by intent</h2>
    {data.intents.map(r=><details key={r.id} className="border-b pb-2">
      <summary className="cursor-pointer">#{r.id} · {r.passed?'Pass':'Fail'} · {r.category}</summary>
      <p className="mt-2 text-sm">Catalogue outcome · {r.feasibility} · {r.calls} tool calls · Original strict {r.original?'pass':'fail'}</p>
    </details>)}
  </main>;
}
