// src/components/Navbar.jsx
import { NavLink } from 'react-router-dom';
import { api } from '../api';

export default function Navbar({ user }) {
  return (
    <nav className="navbar">
      <span className="navbar-logo">🌿 Breathe <span>ESG</span></span>
      <NavLink to="/"       className={({isActive}) => 'nav-link' + (isActive ? ' active' : '')}>Dashboard</NavLink>
      <NavLink to="/upload" className={({isActive}) => 'nav-link' + (isActive ? ' active' : '')}>Upload</NavLink>
      <NavLink to="/review" className={({isActive}) => 'nav-link' + (isActive ? ' active' : '')}>Review</NavLink>
      <NavLink to="/audit"  className={({isActive}) => 'nav-link' + (isActive ? ' active' : '')}>Audit Log</NavLink>
      <span className="navbar-spacer" />
      <span className="navbar-client">
        {user.client || 'No client'} · {user.username}{user.can_edit ? '' : ' (read-only)'}
      </span>
      <button className="btn btn-ghost btn-sm" onClick={api.logout}>Log out</button>
    </nav>
  );
}
