/// <reference types="vite/client" />
import { lazy, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';
import App from './Operations';

const Account = lazy(() => import('./Account'));
createRoot(document.getElementById('root')!).render(
  location.pathname === '/signup'
    ? <Suspense fallback={<p>Loading account…</p>}><Account /></Suspense>
    : <App />
);
