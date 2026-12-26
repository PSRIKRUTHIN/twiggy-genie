import { restoreAccount } from '../session';
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { api } from '../services/api';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [token,setToken] = useState(null);
  const [user,setUser] = useState(null);
  const [cart,setCart] = useState(null);
  const [status,setStatus] = useState('loading');
  const [retry,setRetry] = useState(0);
  const active = useRef(null);
  const reset = useCallback(()=>{
    active.current=null;
    setToken(null);setUser(null);setCart(null);
  },[]);
  const install = useCallback(account=>{
    active.current=account.token;
    setUser(account.user);setToken(account.token);setCart(account.cart);
  },[]);

  useEffect(()=>{
    const controller=new AbortController();
    restoreAccount(api,controller.signal).then(account=>{
      if(controller.signal.aborted)return;
      if(account)install(account);
      setStatus('ready');
    }).catch(()=>{if(!controller.signal.aborted)setStatus('unavailable');});
    return ()=>controller.abort();
  },[retry,install]);

  useEffect(()=>{
    const expire = event=>{if(event.detail===active.current)reset();};
    window.addEventListener('twiggy-expired',expire);
    return ()=>window.removeEventListener('twiggy-expired',expire);
  },[reset]);

  async function authenticate(request) {
    const profile=await request;
    const session={userId:profile.id};
    try {
      const current=await api.getCart(session);
      if(current.user_id!==profile.id)throw new Error('Please reload to check your account.');
      install({user:profile,token:session,cart:current});
    } catch(e) {
      if(e.status===401)throw new Error('Session cookie unavailable. Check browser cookie settings or use the same-origin site.');
      setStatus('unavailable');
      throw e;
    }
  }
  const login=(email,password)=>authenticate(api.login(email,password));
  const register=payload=>authenticate(api.register(payload));
  const logout=async()=>{
    setStatus('signing-out');
    try { await api.logout(token); }
    catch(e) {
      if(e.status!==401){setStatus('logout-failed');return;}
    }
    reset();setStatus('ready');
  };
  const refreshProfile=useCallback(async()=>{
    if(!token)return;
    const fresh=await api.getProfile(token);
    if(active.current===token)setUser(fresh);
  },[token]);
  const refreshCart=useCallback(async()=>{
    if(!token)return;
    try {
      const fresh=await api.getCart(token);
      if(active.current===token)setCart(fresh);
    } catch { /* Preserve last verified totals on temporary errors. */ }
  },[token]);

  if(status!=='ready')return <main role="status" className="mx-auto max-w-lg p-10 text-center">
    <h1 className="mb-4 font-display text-2xl font-bold text-orange-700 dark:text-orange-300">Twiggy Genie</h1>
    {status==='loading' && 'Checking your session… The service may take a moment to wake up.'}
    {status==='signing-out' && 'Signing out…'}
    {status==='logout-failed' && <><p>Sign-out could not be confirmed. Reconnect before leaving this device.</p><button onClick={logout}>Retry sign out</button></>}
    {status==='unavailable' && <><p>The service is temporarily unavailable. Your session has not been cleared.</p>
      <button className="mt-4 rounded-lg bg-orange-700 p-3 text-white" onClick={()=>{setStatus('loading');setRetry(n=>n+1);}}>Retry connection</button></>}
  </main>;

  return (
    <AuthContext.Provider
      value={{
        token,
        user,
        cart,
        login,
        register,
        logout,
        refreshProfile,
        refreshCart,
        setCart,
        setUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
