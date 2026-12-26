import { useEffect, useState } from 'react';

export function Countdown({ order }) {
  const [now, setNow] = useState(Date.now);
  const terminal = ['DELIVERED', 'CANCELLED'].includes(order.status);
  useEffect(() => {
    if (terminal) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [terminal]);
  if (terminal || !order.simulation_ends_at) return null;
  const seconds = Math.max(0, Math.ceil((Date.parse(order.simulation_ends_at) - now) / 1000));
  return <span className="tabular-nums"> · Simulation {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')} left</span>;
}
