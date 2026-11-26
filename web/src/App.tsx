import { useEffect } from "react";
import { BrowserRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { AuthGuard } from "./components/layout/AuthGuard";
import { AdminGuard } from "./components/layout/AdminGuard";
import { SyncIndicator } from "./components/layout/SyncIndicator";
import { AuthProvider } from "./context/AuthContext";
import { AdminPage } from "./pages/AdminPage";
import { ChatPage } from "./pages/ChatPage";
import { CreatePlanPage } from "./pages/CreatePlanPage";
import { HomePage } from "./pages/HomePage";
import { RegisterPage } from "./pages/RegisterPage";
import { LoginPage } from "./pages/LoginPage";
import { JoinTripPage } from "./pages/JoinTripPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { PlannerPage } from "./pages/PlannerPage";
import { TripDetailPage } from "./pages/TripDetailPage";
import { TripsPage } from "./pages/TripsPage";
import { onUnauthorized } from "./lib/api";
import { initOutbox } from "./lib/offline";

/** A 401 anywhere drops the dead token and lands on /login, remembering
 *  where the user was so they can be sent back after signing in. */
function SessionExpiryHandler() {
  const navigate = useNavigate();
  const location = useLocation();
  useEffect(
    () =>
      onUnauthorized(() => {
        navigate("/login", { replace: true, state: { from: location.pathname, expired: true } });
      }),
    [navigate, location.pathname]
  );
  return null;
}

export default function App() {
  useEffect(() => {
    initOutbox();
  }, []);

  return (
    <AuthProvider>
      {/* Full-bleed on phones; the centered phone-frame column only exists
          from the md breakpoint up (real desktop windows). */}
      <div className="relative mx-auto h-full bg-white pt-[env(safe-area-inset-top)] shadow-xl md:max-w-2xl">
        <SyncIndicator />
        <BrowserRouter>
          <SessionExpiryHandler />
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />
            <Route element={<AuthGuard />}>
              <Route path="/" element={<HomePage />} />
              <Route path="/trips" element={<TripsPage />} />
              <Route path="/trips/:tripId" element={<TripDetailPage />} />
              <Route path="/join/:code" element={<JoinTripPage />} />
              <Route path="/create" element={<CreatePlanPage />} />
              <Route path="/planner/:tripId?" element={<PlannerPage />} />
              <Route path="/chat/:tripId?" element={<ChatPage />} />
              <Route element={<AdminGuard />}>
                <Route path="/admin" element={<AdminPage />} />
              </Route>
            </Route>
            <Route path="*" element={<NotFoundPage />} />
          </Routes>
        </BrowserRouter>
      </div>
    </AuthProvider>
  );
}
