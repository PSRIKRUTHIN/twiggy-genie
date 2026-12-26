import { useEffect, useRef, useState } from 'react';
import { Users, Share2 } from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { api } from '../services/api';
import { inr, ist } from '../format';
import { filterMenu, venueLabel } from '../groupMenu';

const panel = 'rounded-3xl border border-stone-200 bg-white p-5 shadow-sm dark:border-stone-800 dark:bg-stone-900';
const field = 'rounded-xl border border-stone-300 px-3 py-2 min-w-0 w-full bg-white dark:border-stone-700 dark:bg-stone-950';
const primary = 'rounded-xl bg-orange-700 px-4 py-2.5 font-semibold text-white hover:bg-orange-800 disabled:opacity-50';
const secondary = 'rounded-xl border border-stone-300 px-3 py-2 font-medium dark:border-stone-600 disabled:opacity-50';

function Menu({ group, token, add, busy }) {
  const [menu, setMenu] = useState(null);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('');
  const [sort, setSort] = useState('rating');
  const [compatible, setCompatible] = useState(true);
  const [amounts, setAmounts] = useState({});
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    api.getMenu(token, group.restaurant_id, true).then(data => {
      if (current) setMenu(data);
    }).catch(() => { if (current) setMenu(false); });
    return () => { current = false; };
  }, [token, group.restaurant_id, attempt]);
  if (menu === null) return <div role="status" className="h-28 rounded-xl bg-orange-100 animate-pulse p-4 text-orange-900">Loading the menu…</div>;
  if (!menu) return <button className={secondary} onClick={() => setAttempt(n=>n+1)}>Menu unavailable. Try again</button>;
  const dishes = filterMenu(menu.dishes,query,category,compatible,sort);
  return <section aria-label="Group menu" className="space-y-4 rounded-2xl bg-stone-50 p-3 dark:bg-stone-950">
    <div className="grid gap-2 sm:grid-cols-3">
      <input className={field} aria-label="Search dishes" placeholder="Search dishes" value={query} onChange={e=>setQuery(e.target.value)}/>
      <select className={field} aria-label="Diet category" value={category} onChange={e=>setCategory(e.target.value)}>
        <option value="">All dishes</option><option value="veg">Vegetarian</option><option value="jain">Jain-friendly</option>
        <option value="egg">Egg</option><option value="nonveg">Nonvegetarian</option>
      </select>
      <select className={field} aria-label="Sort menu" value={sort} onChange={e=>setSort(e.target.value)}>
        <option value="rating">Highest rated</option><option value="low">Price low to high</option><option value="high">Price high to low</option>
      </select>
    </div>
    <label className="flex gap-2"><input type="checkbox" checked={compatible} onChange={e=>setCompatible(e.target.checked)}/>Matches my saved diet and allergies</label>
    <p className="text-xs">Menu labels cannot rule out kitchen cross-contact. Confirm with the restaurant if you have allergies.</p>
    {!dishes.length && <p role="status">No dishes match these filters. Try another search or view restricted items.</p>}
    <div className="grid gap-3 md:grid-cols-2 max-h-[65vh] overflow-y-auto">
      {dishes.map(d=>{
        const qty = amounts[d.id] || 1;
        return <article key={d.id} className="rounded-2xl bg-white p-4 dark:bg-stone-900 space-y-2">
          <div className="flex justify-between gap-2 font-semibold"><h4>{d.name}</h4><span>{inr(d.price)}</span></div>
          <p>{d.veg_type} {d.jain_friendly && '· Jain'} · ★ {d.rating} · Spice {d.spice_level}/5 · {d.prep_minutes} min prep</p>
          <p className="text-xs">Allergens · {d.allergens.join(', ') || 'None listed'}</p>
          {!d.safety_compatible ? <p className="text-red-700 dark:text-red-300">{d.safety_reasons.join(' ') || 'Restricted by your preferences'}</p> :
            <div className="flex flex-wrap items-center gap-2">
              <select className="rounded-lg border p-2 dark:bg-stone-900" aria-label={'Quantity for '+d.name}
                value={qty} onChange={e=>setAmounts({...amounts,[d.id]:Number(e.target.value)})}>
                {Array.from({length:25},(_,i)=><option key={i}>{i+1}</option>)}
              </select>
              <button disabled={busy} className={primary} onClick={()=>add(d,qty)}>Add to group · {inr(qty*d.price)}</button>
            </div>}
        </article>;
      })}
    </div>
  </section>;
}

export function GroupOrderPage({onNavigate,onTrackOrder}) {
  const {token,user,cart} = useAuth();
  const {notify} = useToast();
  const [groups,setGroups] = useState([]);
  const [venues,setVenues] = useState([]);
  const [query,setQuery] = useState('');
  const [title,setTitle] = useState('');
  const [rid,setRid] = useState('');
  const [code,setCode] = useState(()=>new URLSearchParams(location.hash.slice(1)).get('join') || '');
  const [active,setActive] = useState('');
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [preview,setPreview] = useState(null);
  const lock = useRef(false);
  const version = useRef(0);
  const hasOpen = groups.some(g=>g.status==='OPEN');
  useEffect(()=>{
    if (!token) return;
    let current = true;
    api.groupRestaurants(token).then(rows=>{if(current)setVenues(rows);})
      .catch(()=>{if(current)setError('Could not load restaurants. Reopen Groups to retry.');});
    return ()=>{current=false;};
  },[token]);
  useEffect(()=>{
    if (!token) return;
    let current = true, pending = false;
    async function refresh(){
      if (document.hidden || lock.current || pending) return;
      const revision = version.current;
      pending=true;
      try {
        const list = await api.listGroups(token);
        if (current && revision===version.current) setGroups(old=>
          old.length===list.length && old.every((g,i)=>g.id===list[i].id && g.updated_at===list[i].updated_at) ? old : list);
      } catch { if(current)setError('Could not refresh shared carts. Check your connection.'); }
      finally { pending=false; }
    }
    refresh();
    const timer = hasOpen && setInterval(refresh,12000);
    document.addEventListener('visibilitychange',refresh);
    return ()=>{current=false;clearInterval(timer);document.removeEventListener('visibilitychange',refresh);};
  },[token,hasOpen]);
  if (!user) return <main className="p-10 text-center"><button className={primary} onClick={()=>onNavigate('login')}>Sign in to create or join a group</button></main>;
  const filtered = venues.filter(r=>venueLabel(r).toLowerCase().includes(query.trim().toLowerCase()));
  function save(g) {setGroups(prev=>[g,...prev.filter(row=>row.id!==g.id)]);}
  async function run(fn) {
    if(lock.current)return;
    lock.current=true;
    version.current++;
    setBusy(true);setError('');
    try { await fn(); }
    catch(e) {setError(e.message);notify(e.message,'error');}
    finally {lock.current=false;setBusy(false);}
  }
  function copy(value) {
    if (!navigator.clipboard) { setError('Clipboard access unavailable. Select the invitation code to copy it.'); return; }
    run(async()=>{await navigator.clipboard.writeText(value);notify('Copied to clipboard','success');});
  }
  function change(g,d,quantity){
    run(async()=>{
      save(await api.editGroupItem(token,g.id,d.dish_id,quantity));
      setPreview(null);
    });
  }
  return <main className="mx-auto max-w-5xl px-4 py-8 text-sm space-y-6">
    <div><h1 className="flex items-center gap-3 font-display text-3xl font-bold"><Users/>Group orders</h1>
      <p className="mt-2">Choose one restaurant, invite friends and build your own plates. The host confirms the order.</p></div>
    {error && <p role="alert" className="rounded-xl bg-red-50 p-3 text-red-800">{error}</p>}
    <div className="grid gap-4 md:grid-cols-2">
      <form className={panel+' space-y-3 min-w-0'} onSubmit={e=>{e.preventDefault();run(async()=>{
        save(await api.createGroup(token,title.trim(),rid));setTitle('');setRid('');notify('Group created','success');
      });}}>
        <h2 className="font-display text-xl font-bold">Create a group</h2>
        <label className="block">Group name<input required minLength={2} maxLength={80} className={field} placeholder="Friday lunch" value={title} onChange={e=>setTitle(e.target.value)}/></label>
        <input className={field} type="search" placeholder={'Search restaurants in '+user.city} aria-label="Search restaurants" value={query} onChange={e=>{setQuery(e.target.value);setRid('');}}/>
        <select required className={field} aria-label="Restaurant" value={rid} onChange={e=>setRid(e.target.value)}>
          <option value="">{filtered.length?'Choose a restaurant':'No restaurants found'}</option>
          {filtered.map(r=><option key={r.id} disabled={!r.is_open} value={r.id}>{venueLabel(r)}</option>)}
        </select>
        {rid && <p>{venueLabel(venues.find(r=>r.id===rid))}</p>}
        <button disabled={busy || !rid || title.trim().length<2} className={primary}>Create group order</button>
      </form>
      <form className={panel+' space-y-4'} onSubmit={e=>{e.preventDefault();run(async()=>{
        const g=await api.joinGroup(token,code.trim().toUpperCase());
        notify(groups.some(row=>row.id===g.id)?'You are already a member.':'Joined '+g.title,'success');
        save(g);setCode('');history.replaceState(null,'',location.pathname);
      });}}>
        <Share2 className="text-orange-600"/><h2 className="font-display text-xl font-bold">Join friends</h2>
        <label className="block">Invitation code<input required pattern="[A-Fa-f0-9]{6}" maxLength={6} className={field+' uppercase tracking-widest'} value={code} onChange={e=>setCode(e.target.value.trim())}/></label>
        <button className={primary} disabled={busy}>Join group</button>
        <p>New invitations last seven days. Share only with your group.</p>
      </form>
    </div>
    {groups.map(g=>{
      const host=g.owner_id===user.id, open=g.status==='OPEN';
      const cap=cart?.budget_limit ?? user.default_budget;
      const over=cap!=null && g.combined_total>cap;
      const quote=preview?.id===g.id && preview.version===g.updated_at && preview;
      return <section key={g.id} className={panel+' space-y-5'}>
        <div className="flex flex-wrap justify-between gap-3"><div><p className="text-xs font-bold uppercase tracking-wide text-orange-700 dark:text-orange-300">{g.status} · {g.restaurant_name}</p>
          <h2 className="text-2xl font-bold break-words">{g.title}</h2><p>Hosted by {g.owner_name}</p></div>
          {open && <div className="flex flex-wrap items-center gap-2"><strong className="font-mono text-lg tracking-widest">{g.share_code}</strong>
            <button className={secondary} onClick={()=>copy(g.share_code)}>Copy code</button>
            <button className={secondary} onClick={()=>copy(location.origin+location.pathname+'#join='+g.share_code)}>Copy invite link</button></div>}</div>
        {open && <button className={primary} aria-expanded={active===g.id} onClick={()=>setActive(active===g.id?'':g.id)}>{active===g.id?'Close menu':'Browse menu'}</button>}
        {open && active===g.id && <Menu group={g} token={token} busy={busy} add={(d,q)=>run(async()=>{
          save(await api.addGroupItem(token,g.id,d.id,q));setPreview(null);notify('Added '+d.name,'success');
        })}/>}
        <div className="grid gap-4 sm:grid-cols-2">
          {g.participants.map(p=><article key={p.user_id} className="rounded-2xl border border-stone-200 p-4 dark:border-stone-700 space-y-2">
            <strong>{p.name} {p.user_id===g.owner_id && '· Host'} {p.user_id===user.id && '· You'}</strong> · {p.diet}
            {!p.items.length && <p>No items yet</p>}
            {p.items.map(d=><div key={d.dish_id}><div className="flex justify-between gap-2"><span>{d.quantity} × {d.dish_name}</span><span>{inr(d.line_total)}</span></div>
              {open && p.user_id===user.id && <div className="flex gap-2 mt-1">
                <button disabled={busy||d.quantity===1} className={secondary} aria-label={'Decrease '+d.dish_name} onClick={()=>change(g,d,d.quantity-1)}>−</button>
                <button disabled={busy||d.quantity>=25} className={secondary} aria-label={'Increase '+d.dish_name} onClick={()=>change(g,d,d.quantity+1)}>+</button>
                <button disabled={busy} className={secondary} onClick={()=>change(g,d,0)}>Remove</button></div>}</div>)}
            {p.safety_warnings.map(w=><p key={w} className="text-orange-700 dark:text-orange-300">{w}</p>)}
            <p className="text-xs">Food {inr(p.subtotal)} · Delivery {inr(p.delivery_share)} · GST {inr(p.gst_share)}</p>
            <p className="font-bold">Share {inr(p.payable)}</p>
          </article>)}
        </div>
        <div className="rounded-2xl bg-orange-50 p-4 text-orange-950 space-y-1">
          <p>Delivery and GST are split in proportion to each food subtotal, rounded to the paise.</p>
          <p>Subtotal {inr(g.combined_subtotal)} · Delivery {inr(g.delivery_fee)} · GST {inr(g.taxes)}</p>
          <p className="font-bold text-xl">Group total {inr(g.combined_total)}</p>
          {host && open && over && <p>Above your checkout limit of {inr(cap)}. Reduce the shared cart before checkout.</p>}
        </div>
        {open && host && <button className={primary} disabled={busy || over || !g.combined_subtotal} onClick={()=>run(async()=>{
          const data=await api.previewGroup(token,g.id);setPreview({...data,id:g.id,version:g.updated_at});
        })}>Review group order</button>}
        {open && !host && <p>Only the host can place this simulated order.</p>}
        {open && host && quote && <section className="space-y-3 border-t pt-3">
          <h3 className="font-bold text-lg">{quote.restaurant_name} · {quote.estimated_eta_minutes} min</h3>
          <p>Deliver to {quote.delivery_address} · Expires {ist(quote.expires_at)} IST</p>
          {quote.items.map((d,i)=><p key={i}>{d.quantity} × {d.dish_name} · {inr(d.line_total)}</p>)}
          <p>Food {inr(quote.subtotal)} + delivery {inr(quote.delivery_fee)} + GST {inr(quote.taxes)}</p>
          <button className={primary} disabled={busy} onClick={()=>run(async()=>{
            let hv;
            if(quote.requires_high_value_confirm){
              if(!window.confirm('High-value order. Confirm the full '+inr(quote.total)+' again?'))return;
              hv=(await api.confirmGroupHighValue(token,g.id,quote.total)).high_value_confirmation_token;
            }
            const result=await api.finalizeGroup(token,g.id,quote.confirmation_id,hv);
            setPreview(null);save(result.group);onTrackOrder(result.order.id);
          })}>Confirm simulated order · {inr(quote.total)}</button>
          <button className={secondary} onClick={()=>setPreview(null)}>Close preview</button>
        </section>}
        {!open && host && g.final_order_id && <button className={secondary} onClick={()=>onTrackOrder(g.final_order_id)}>Track order</button>}
      </section>;
    })}
  </main>;
}
