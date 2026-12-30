// src/pages/Login.jsx
import { useState } from 'react';
import { api } from '../api';

export default function Login({ message, onLogin }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState(message);
  const [busy, setBusy] = useState(false);

  const start = async (login) => {
    setBusy(true);
    setError('');
    try {
      onLogin(await login());
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };

  return (
    <main className="login">
      <h1 className="page-title">🌿 Breathe ESG</h1>
      <div className="card login-card">
        <button className="btn btn-green btn-full" disabled={busy} onClick={() => start(api.demoLogin)}>
          Look around with the demo account
        </button>
        <p className="login-note">Read-only, no password needed. The first start can take up to a minute.</p>

        <form className="login-form" onSubmit={e => { e.preventDefault(); start(() => api.login(username, password)); }}>
          <label htmlFor="username">Username</label>
          <input id="username" className="filter-input" autoComplete="username" required
            value={username} onChange={e => setUsername(e.target.value)} />
          <label htmlFor="password">Password</label>
          <input id="password" className="filter-input" type="password" autoComplete="current-password" required
            value={password} onChange={e => setPassword(e.target.value)} />
          <button className="btn btn-ghost btn-full" type="submit" disabled={busy}>Log in</button>
        </form>

        {busy && <div className="login-note"><span className="spinner" /> Waiting for the server…</div>}
        {error && <div className="login-error" role="alert">{error}</div>}
      </div>
    </main>
  );
}
