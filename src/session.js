// Only retry session and cart reads. Authentication mutations never replay.
export async function restoreAccount(api, signal, attempts=3) {
  for (let attempt=0; attempt<attempts; attempt++) {
    if (signal.aborted) return null;
    const controller = new AbortController();
    const stop = () => controller.abort();
    signal.addEventListener('abort',stop,{once:true});
    const timer = setTimeout(stop,25000);
    try {
      const user = await api.session(controller.signal);
      if (!user?.id) throw new Error('Session unavailable');
      const token = {userId:user.id};
      const cart = await api.getCart(token, controller.signal);
      if (cart?.user_id !== user.id) throw new Error('Account changed');
      return {user, token, cart};
    } catch (e) {
      if (signal.aborted || e.status===401) return null;
      if (attempt+1===attempts || (e.status>=400 && e.status<500 && e.status!==429)) throw e;
      await new Promise(resolve=>setTimeout(resolve,500*(attempt+1)));
    } finally {
      clearTimeout(timer);
      signal.removeEventListener('abort',stop);
    }
  }
}
