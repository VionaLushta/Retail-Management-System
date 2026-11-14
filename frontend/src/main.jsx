import React from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { AppProvider } from './contexts/AppContext';
import AppRoutes from './routes/AppRoutes';
import './styles/app.css';

const mode = import.meta.env.VITE_DATA_MODE || 'live';
if (!['live','demo'].includes(mode)) throw new Error('Unsupported data mode.');
createRoot(document.getElementById('root')).render(<React.StrictMode><BrowserRouter><AppProvider initialDemo={mode === 'demo'}><AppRoutes/></AppProvider></BrowserRouter></React.StrictMode>);
