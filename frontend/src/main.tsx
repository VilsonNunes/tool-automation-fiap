import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { lazy, Suspense } from 'react';
const Evidencias = lazy(() => import('./Evidencias'));
import './styles/tokens.css';
import './styles/app.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {location.search === '?evidencias' ? <Suspense fallback="Carregando…"><Evidencias /></Suspense> : <App />}
  </StrictMode>,
);
