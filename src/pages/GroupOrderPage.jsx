import { inr } from '../format';
import { AlertTriangle, CheckCircle2, Users } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { api } from '../services/api';

export function GroupOrderPage({ onNavigate, onTrackOrder }) {
  const { token, user } = useAuth();
  const { notify } = useToast();
  const [groups, setGroups] = useState([]);
  const [title, setTitle] = useState('Friday Team Dinner');
  const [restaurantId, setRestaurantId] = useState('R001');
  const [joinCode, setJoinCode] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('join') || '');
  const [dishInputs, setDishInputs] = useState({});
  const [busy, setBusy] = useState(false);

  const loadGroups = useCallback(() => {
    if (!token) return;
    api
      .listGroups(token)
      .then(setGroups)
      .catch((err) => notify(err instanceof Error ? err.message : 'Unable to load groups.', 'error'));
  }, [token, notify]);

  useEffect(() => {
    loadGroups();
  }, [loadGroups]);

  if (!token || !user) {
    return (
      <main className="mx-auto max-w-xl px-4 py-20 text-center">
        <p className="text-sm text-stone-600 dark:text-stone-400">
          Sign in to create or join shared group orders.
        </p>
        <button
          onClick={() => onNavigate('login')}
          className="mt-4 rounded-xl bg-orange-600 px-5 py-2.5 text-sm font-semibold text-white cursor-pointer"
        >
          Sign in
        </button>
      </main>
    );
  }

  const handleCreate = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const grp = await api.createGroup(token, title, restaurantId.trim().toUpperCase());
      setGroups((prev) => [grp, ...prev]);
      notify(`Created group order with share code ${grp.share_code}.`, 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not create group order.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleJoin = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const grp = await api.joinGroup(token, joinCode.trim().toUpperCase());
      setJoinCode('');
      window.history.replaceState(null, '', window.location.pathname);
      setGroups((prev) => [grp, ...prev.filter((g) => g.id !== grp.id)]);
      notify(`Joined ${grp.title}!`, 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not join group.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleAddItem = async (groupId) => {
    const dishId = (dishInputs[groupId] || '').trim().toUpperCase();
    if (!dishId) return;
    setBusy(true);
    try {
      const updated = await api.addGroupItem(token, groupId, dishId, 1);
      setGroups((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
      setDishInputs((prev) => ({ ...prev, [groupId]: '' }));
      notify(`Added ${dishId} to shared cart.`, 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Item rejected by safety rules.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleFinalize = async (group) => {
    setBusy(true);
    try {
      const preview = await api.previewGroup(token, group.id);
      const lines = preview.items.map(item => item.quantity + ' × ' + item.dish_name).join('\n');
      if (!window.confirm(lines + '\nPlace group order for ' + inr(preview.total) + '?')) return;
      let hvToken = null;
      if (preview.requires_high_value_confirm) {
        if (!window.confirm('Confirm high-value group order of ' + inr(preview.total) + ' again?')) return;
        const hv = await api.confirmGroupHighValue(token, group.id, preview.total);
        hvToken = hv.high_value_confirmation_token;
      }
      const res = await api.finalizeGroup(token, group.id, preview.confirmation_id, hvToken);
      setGroups((prev) => prev.map((g) => (g.id === res.group.id ? res.group : g)));
      notify(`Group order finalized as ${res.order.id}!`, 'success');
      onTrackOrder(res.order.id);
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not finalize group order.', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-5xl px-4 py-10 sm:px-6">
      <h1 className="font-display text-3xl font-bold text-stone-900 dark:text-stone-100">
        Group Ordering
      </h1>
      <p className="mt-1 text-sm text-stone-600 dark:text-stone-400">
        Share a code to build one restaurant cart together with per-participant diet/allergen
        validation and owner-only finalize.
      </p>

      <div className="mt-6 grid grid-cols-1 gap-4 md:grid-cols-2">
        <form
          onSubmit={handleCreate}
          className="rounded-2xl border border-stone-200 bg-white p-5 dark:border-stone-800 dark:bg-[#171513]"
        >
          <h2 className="font-display text-base font-semibold text-stone-900 dark:text-stone-100">
            Start a Group Order
          </h2>
          <div className="mt-3 space-y-2.5">
            <input
              required
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Group title"
              className="w-full rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 text-sm dark:border-stone-700 dark:bg-stone-900"
            />
            <input
              required
              type="text"
              value={restaurantId}
              onChange={(e) => setRestaurantId(e.target.value)}
              placeholder="Restaurant ID (e.g. R001)"
              className="w-full rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-sm dark:border-stone-700 dark:bg-stone-900"
            />
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-xl bg-orange-600 px-4 py-2 text-sm font-medium text-white hover:bg-orange-700 disabled:opacity-50 cursor-pointer"
            >
              Create Shareable Group
            </button>
          </div>
        </form>

        <form
          onSubmit={handleJoin}
          className="rounded-2xl border border-stone-200 bg-white p-5 dark:border-stone-800 dark:bg-[#171513]"
        >
          <h2 className="font-display text-base font-semibold text-stone-900 dark:text-stone-100">
            Join with Share Code
          </h2>
          <div className="mt-3 space-y-2.5">
            <input
              required
              type="text"
              value={joinCode}
              onChange={(e) => setJoinCode(e.target.value)}
              placeholder="Enter 6-character code"
              className="w-full rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-sm uppercase dark:border-stone-700 dark:bg-stone-900"
            />
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-xl border border-stone-300 px-4 py-2 text-sm font-medium text-stone-800 hover:bg-stone-100 dark:border-stone-700 dark:text-stone-200 dark:hover:bg-stone-800 cursor-pointer"
            >
              Join Group Cart
            </button>
          </div>
        </form>
      </div>

      {/* Active Groups */}
      <div className="mt-8 space-y-4">
        {groups.length === 0 ? (
          <div className="rounded-2xl border border-stone-200 bg-white p-10 text-center dark:border-stone-800 dark:bg-[#171513]">
            <Users className="mx-auto h-8 w-8 text-stone-300 dark:text-stone-700" />
            <p className="mt-2 text-sm text-stone-500 dark:text-stone-400">
              No active group orders yet.
            </p>
          </div>
        ) : (
          groups.map((grp) => {
            const isOwner = grp.owner_id === user.id;
            return (
              <div
                key={grp.id}
                className="rounded-2xl border border-stone-200 bg-white p-5 dark:border-stone-800 dark:bg-[#171513]"
              >
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-stone-200 pb-3 dark:border-stone-800">
                  <div>
                    <p className="font-mono text-xs text-orange-600">
                      Code: {grp.share_code} · {grp.status} · {grp.restaurant_id}
                      {grp.status === 'OPEN' && <button type="button" className="ml-2 underline"
                        onClick={async () => {
                          try {
                            await navigator.clipboard.writeText(window.location.origin + '/#join=' + grp.share_code);
                            notify('Invite link copied.', 'success');
                          } catch {
                            notify('Share the group code shown here.', 'info');
                          }
                        }}>Copy invite link</button>}
                    </p>
                    <h3 className="font-display text-xl font-semibold text-stone-900 dark:text-stone-100">
                      {grp.title}
                    </h3>
                    <p className="text-xs text-stone-500 dark:text-stone-400">
                      {grp.restaurant_name} · Host: {grp.owner_name}
                    </p>
                  </div>
                  <p className="font-mono text-base font-semibold tabular-nums">
                    {inr(grp.combined_total)}
                  </p>
                </div>

                <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
                  {grp.participants.map((p) => (
                    <div
                      key={p.user_id}
                      className="rounded-xl border border-stone-200 p-3 dark:border-stone-800"
                    >
                      <div className="flex justify-between text-xs">
                        <span className="font-semibold text-stone-900 dark:text-stone-100">
                          {p.name} ({p.diet})
                        </span>
                        <span className="font-mono tabular-nums">{inr(p.subtotal)}</span>
                      </div>
                      {p.allergens.length > 0 && (
                        <p className="mt-0.5 text-[11px] text-stone-500">
                          Allergies: {p.allergens.join(', ')}
                        </p>
                      )}
                      {p.items.length > 0 ? (
                        <ul className="mt-2 space-y-0.5 text-xs text-stone-700 dark:text-stone-300">
                          {p.items.map((it) => (
                            <li key={it.dish_id}>
                              {it.quantity}× {it.dish_name}
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="mt-2 text-xs text-stone-400">No items added yet.</p>
                      )}
                      {p.safety_warnings.map((w, i) => (
                        <p
                          key={i}
                          className="mt-1.5 flex items-start gap-1 text-[11px] text-amber-700 dark:text-amber-400"
                        >
                          <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                          {w}
                        </p>
                      ))}
                    </div>
                  ))}
                </div>

                {grp.status === 'OPEN' && (
                  <div className="mt-4 space-y-3 border-t border-stone-200 pt-4 dark:border-stone-800">
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        type="text"
                        value={dishInputs[grp.id] || ''}
                        onChange={(e) =>
                          setDishInputs((prev) => ({ ...prev, [grp.id]: e.target.value }))
                        }
                        placeholder="Dish ID from this restaurant (e.g. D0001)"
                        className="flex-1 rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-xs dark:border-stone-700 dark:bg-stone-900"
                      />
                      <button
                        disabled={busy}
                        onClick={() => handleAddItem(grp.id)}
                        className="rounded-xl border border-stone-300 px-3.5 py-2 text-xs font-medium text-stone-800 hover:bg-stone-100 dark:border-stone-700 dark:text-stone-200 cursor-pointer"
                      >
                        Add My Dish
                      </button>
                      {isOwner && (
                        <button
                          disabled={busy}
                          onClick={() => handleFinalize(grp)}
                          className="inline-flex items-center gap-1 rounded-xl bg-green-700 px-4 py-2 text-xs font-semibold text-white hover:bg-green-800 disabled:opacity-50 cursor-pointer"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Review Group Order
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </main>
  );
}
