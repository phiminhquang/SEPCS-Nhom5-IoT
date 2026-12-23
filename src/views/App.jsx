import Simulate from "./pages/Simulate";
import Sensors from "./pages/Sensors";
import Safety from "./pages/Safety";
import StationLayout from "./components/StationLayout";
import About from "./pages/About";
import Alerts from "./pages/Alerts";
import Commands from "./pages/Commands";
import Users from "./pages/Users";
import ParkingMap from "./pages/ParkingMap";
import { useAlerts } from "./hooks/useAlerts";
import Signup from "./pages/Signup";
import ForgotPassword from "./pages/ForgotPassword";
import AuthCallback from "./pages/AuthCallback";
import ChangePassword from "./pages/ChangePassword";
import { restoreSession, completeAuthCallback } from "./services/api";
import React, { useEffect } from "react";
import { Routes, Route, useLocation } from "react-router-dom";
import Dashboard from "./pages/Dashboard";
import History from "./pages/History";
import HistoryByRole from "./pages/HistoryByRole";
import Login from "./pages/Login";
import Control from "./pages/Control";
import Parking from "./pages/Parking";
import Profile from "./pages/Profile";
import Camera from "./pages/Camera";
import RequireAuth from "./components/RequireAuth";
export default function App() {
  const location = useLocation();
  useEffect(() => {
    if (location.pathname === "/auth/callback") completeAuthCallback();
    else restoreSession();
  }, []);
  useAlerts();
  return (
    <StationLayout>
      <Routes>
        <Route path="/" element={<Dashboard />} />
        <Route path="/about" element={<About />} />
        <Route path="/map" element={<ParkingMap />} />
        <Route
          path="/alerts"
          element={
            <RequireAuth>
              <Alerts />
            </RequireAuth>
          }
        />
        <Route
          path="/commands"
          element={
            <RequireAuth admin>
              <Commands />
            </RequireAuth>
          }
        />
        <Route
          path="/users"
          element={
            <RequireAuth admin>
              <Users />
            </RequireAuth>
          }
        />
        <Route
          path="/history"
          element={
            <RequireAuth>
              <HistoryByRole />
            </RequireAuth>
          }
        />
        <Route
          path="/simulate"
          element={
            <RequireAuth admin>
              <Simulate />
            </RequireAuth>
          }
        />
        <Route
          path="/telemetry"
          element={
            <RequireAuth admin>
              <Sensors />
            </RequireAuth>
          }
        />
        <Route
          path="/safety"
          element={
            <RequireAuth admin>
              <Safety />
            </RequireAuth>
          }
        />
        <Route path="/login" element={<Login />} />
        <Route path="/signup" element={<Signup />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/auth/callback" element={<AuthCallback />} />
        <Route
          path="/password"
          element={
            <RequireAuth>
              <ChangePassword />
            </RequireAuth>
          }
        />
        <Route
          path="/parking"
          element={
            <RequireAuth>
              <Parking />
            </RequireAuth>
          }
        />
        <Route
          path="/profile"
          element={
            <RequireAuth>
              <Profile />
            </RequireAuth>
          }
        />
        {["sessions"].map((kind, i) => (
          <Route
            key={kind}
            path={"/" + kind}
            element={
              <RequireAuth admin>
                <History kind={kind} title={"Lịch sử phiên sạc toàn bãi"} />
              </RequireAuth>
            }
          />
        ))}
        <Route
          path="/control"
          element={
            <RequireAuth admin>
              <Control />
            </RequireAuth>
          }
        />
        <Route
          path="/camera"
          element={
            <RequireAuth admin>
              <Camera />
            </RequireAuth>
          }
        />
        <Route path="*" element={<h1>Không tìm thấy trang</h1>} />
      </Routes>
    </StationLayout>
  );
}
