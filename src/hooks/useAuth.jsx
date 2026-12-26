import { createContext, useCallback, useContext, useState } from 'react';
import { api } from '../services/api';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  // Stored strictly in JS memory — never persisted to localStorage/sessionStorage
  const [token, setToken] = useState(null);
  const [user, setUser] = useState(null);
  const [cart, setCart] = useState(null);

  const loadCart = useCallback(async (jwt) => {
    try {
      const nextCart = await api.getCart(jwt);
      setCart(nextCart);
    } catch {
      setCart(null);
    }
  }, []);

  const login = useCallback(
    async (email, password) => {
      const res = await api.login(email, password);
      setToken(res.access_token);
      setUser(res.user);
      await loadCart(res.access_token);
    },
    [loadCart]
  );

  const register = useCallback(
    async (payload) => {
      const res = await api.register(payload);
      setToken(res.access_token);
      setUser(res.user);
      await loadCart(res.access_token);
    },
    [loadCart]
  );

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
    setCart(null);
  }, []);

  const refreshProfile = useCallback(async () => {
    if (!token) return;
    const fresh = await api.getProfile(token);
    setUser(fresh);
  }, [token]);

  const refreshCart = useCallback(async () => {
    if (!token) return;
    await loadCart(token);
  }, [token, loadCart]);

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
