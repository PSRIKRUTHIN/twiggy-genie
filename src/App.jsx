import { RenderBoundary } from './components/RenderBoundary';
import { lazy, Suspense, useState } from 'react';
import { Navbar } from './components/Navbar';
import { ToastContainer } from './components/ToastContainer';
import { AuthProvider, useAuth } from './hooks/useAuth';
import { ThemeProvider } from './hooks/useTheme';
import { ToastProvider } from './hooks/useToast';
import { AuthPages } from './pages/AuthPages';
import { LandingPage } from './pages/LandingPage';

const ChatDashboard = lazy(() => import('./pages/ChatDashboard').then(m => ({ default: m.ChatDashboard })));
const EvaluationsPage = lazy(() => import('./pages/EvaluationsPage').then(m => ({ default: m.EvaluationsPage })));
const GroupOrderPage = lazy(() => import('./pages/GroupOrderPage').then(m => ({ default: m.GroupOrderPage })));
const OrderTrackingPage = lazy(() => import('./pages/OrderTrackingPage').then(m => ({ default: m.OrderTrackingPage })));
const ProfilePage = lazy(() => import('./pages/ProfilePage').then(m => ({ default: m.ProfilePage })));
const RestaurantsPage = lazy(() => import('./pages/RestaurantsPage').then(m => ({ default: m.RestaurantsPage })));
const RestaurantMenuPage = lazy(() => import('./pages/RestaurantMenuPage').then(m => ({ default: m.RestaurantMenuPage })));
const CartPage = lazy(() => import('./pages/CartPage').then(m => ({ default: m.CartPage })));
const OrderHistoryPage = lazy(() => import('./pages/OrderHistoryPage').then(m => ({ default: m.OrderHistoryPage })));

function AppShell() {
  const { user } = useAuth();
  const [route, setRoute] = useState(() => /^#join=[A-F0-9]{6}$/.test(window.location.hash) ? 'groups' : user ? (sessionStorage.getItem('tracking-'+user.id)?'tracking':'chat') : 'landing');
  const [selectedRestaurantId, setSelectedRestaurantId] = useState(null);
  const [selectedOrderId, setSelectedOrderId] = useState(() => sessionStorage.getItem('tracking-'+user?.id));

  const navigate = next=>{
    if(user && next!=='tracking')sessionStorage.removeItem('tracking-'+user.id);
    setRoute(next);
  };
  const openRestaurant = (restaurantId) => {
    setSelectedRestaurantId(restaurantId);
    setRoute('menu');
  };

  const openOrderTracking = (orderId) => {
    sessionStorage.setItem('tracking-'+user.id, orderId);
    setSelectedOrderId(orderId);
    setRoute('tracking');
  };

  return (
    <div className="min-h-screen bg-[#faf7f2] text-stone-900 transition-colors dark:bg-[#12100e] dark:text-stone-100">
      <Navbar route={route} onNavigate={navigate} />

      <RenderBoundary key={route + (user?.id || '')} fallback={<main className="p-10" role="alert">This view could not load. <button onClick={()=>setRoute('landing')}>Return home</button></main>}>
      <Suspense fallback={<p className="p-10" role="status">Loading…</p>}>
      {route === 'landing'  && (
        <LandingPage onNavigate={navigate} isAuthenticated={Boolean(user)} />
      )}
      {route === 'login' && <AuthPages mode="login" onNavigate={navigate} />}
      {route === 'register' && <AuthPages mode="register" onNavigate={navigate} />}
      {route === 'chat' && (
        <ChatDashboard
          onNavigate={navigate}
          onSelectRestaurant={openRestaurant}
          onTrackOrder={openOrderTracking}
        />
      )}
      {route === 'restaurants' && (
        <RestaurantsPage onNavigate={navigate} onSelectRestaurant={openRestaurant} />
      )}
      {route === 'menu' && (
        <RestaurantMenuPage restaurantId={selectedRestaurantId} onNavigate={navigate} />
      )}
      {route === 'cart' && (
        <CartPage onNavigate={navigate} onTrackOrder={openOrderTracking} />
      )}
      {route === 'tracking' && (
        <OrderTrackingPage orderId={selectedOrderId} onNavigate={navigate} />
      )}
      {route === 'history' && (
        <OrderHistoryPage onNavigate={navigate} onTrackOrder={openOrderTracking} />
      )}
      {route === 'profile' && <ProfilePage onNavigate={navigate} />}
      {route === 'groups' && (
        <GroupOrderPage onNavigate={navigate} onTrackOrder={openOrderTracking} />
      )}
      {route === 'evals' && <EvaluationsPage />}

      </Suspense>
      </RenderBoundary>
      <ToastContainer />
    </div>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <AppShell />
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  );
}
