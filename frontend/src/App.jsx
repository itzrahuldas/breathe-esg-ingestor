// src/App.jsx
import { useEffect, useState } from 'react';
import { BrowserRouter, Route, Routes, Navigate } from 'react-router-dom';
import { api } from './api';
import Navbar from './components/Navbar';
import { ToastContainer } from './components/Toast';
import Dashboard from './pages/Dashboard';
import Login     from './pages/Login';
import Upload    from './pages/Upload';
import Review    from './pages/Review';
import AuditLog  from './pages/AuditLog';

export default function App() {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(api.hasToken());

  useEffect(() => {
    api.setOnSignedOut(() => setUser(null));
    if (api.hasToken()) api.me().then(setUser).catch(() => {}).finally(() => setChecking(false));
  }, []);

  if (checking) return <main className="login"><span className="spinner" /></main>;
  if (!user) return <Login onLogin={setUser} />;

  return (
    <BrowserRouter>
      <Navbar user={user} />
      <Routes>
        <Route path="/"       element={<Dashboard />} />
        <Route path="/upload" element={<Upload canEdit={user.can_edit} />} />
        <Route path="/review" element={<Review canEdit={user.can_edit} />} />
        <Route path="/audit"  element={<AuditLog />} />
        <Route path="*"       element={<Navigate to="/" replace />} />
      </Routes>
      <ToastContainer />
    </BrowserRouter>
  );
}
