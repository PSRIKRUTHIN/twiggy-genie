import { useState } from 'react';
import { Navbar } from './components/Navbar';
import { ToastContainer } from './components/ToastContainer';
import { AuthProvider, useAuth } from './hooks/useAuth';
import { ThemeProvider } from './hooks/useTheme';
import { ToastProvider } from './hooks/useToast';
import { AuthPages } from './pages/AuthPages';
import { CartPage } from './pages/CartPage';
import { ChatDashboard } from './pages/ChatDashboard';
import { EvaluationsPage } from './pages/EvaluationsPage';
import { GroupOrderPage } from './pages/GroupOrderPage';
import { LandingPage } from './pages/LandingPage';
import { OrderHistoryPage } from './pages/OrderHistoryPage';
import { OrderTrackingPage } from './pages/OrderTrackingPage';
import { ProfilePage } from './pages/ProfilePage';
import { RestaurantMenuPage } from './pages/RestaurantMenuPage';
import { RestaurantsPage } from './pages/RestaurantsPage';

function AppShell() {
  const { user } = useAuth();
  const [route, setRoute] = useState(() => /^#join=[A-F0-9]{6}$/.test(window.location.hash) ? 'groups' : 'landing');
  const [selectedRestaurantId, setSelectedRestaurantId] = useState(null);
  const [selectedOrderId, setSelectedOrderId] = useState(null);

  const openRestaurant = (restaurantId) => {
    setSelectedRestaurantId(restaurantId);
    setRoute('menu');
  };

  const openOrderTracking = (orderId) => {
    setSelectedOrderId(orderId);
    setRoute('tracking');
  };

  return (
    <div className="min-h-screen bg-[#faf7f2] text-stone-900 transition-colors dark:bg-[#12100e] dark:text-stone-100">
      <Navbar route={route} onNavigate={setRoute} />

      {route === 'landing' && (
        <LandingPage onNavigate={setRoute} isAuthenticated={Boolean(user)} />
      )}
      {route === 'login' && <AuthPages mode="login" onNavigate={setRoute} />}
      {route === 'register' && <AuthPages mode="register" onNavigate={setRoute} />}
      {route === 'chat' && (
        <ChatDashboard
          onNavigate={setRoute}
          onSelectRestaurant={openRestaurant}
          onTrackOrder={openOrderTracking}
        />
      )}
      {route === 'restaurants' && (
        <RestaurantsPage onNavigate={setRoute} onSelectRestaurant={openRestaurant} />
      )}
      {route === 'menu' && (
        <RestaurantMenuPage restaurantId={selectedRestaurantId} onNavigate={setRoute} />
      )}
      {route === 'cart' && (
        <CartPage onNavigate={setRoute} onTrackOrder={openOrderTracking} />
      )}
      {route === 'tracking' && (
        <OrderTrackingPage orderId={selectedOrderId} onNavigate={setRoute} />
      )}
      {route === 'history' && (
        <OrderHistoryPage onNavigate={setRoute} onTrackOrder={openOrderTracking} />
      )}
      {route === 'profile' && <ProfilePage onNavigate={setRoute} />}
      {route === 'groups' && (
        <GroupOrderPage onNavigate={setRoute} onTrackOrder={openOrderTracking} />
      )}
      {route === 'evals' && <EvaluationsPage />}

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
