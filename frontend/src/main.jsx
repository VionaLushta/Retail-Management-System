import React from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { AppProvider } from './contexts/AppContext';
import AppRoutes from './routes/AppRoutes';
import './styles/app.css';
import './styles/preferences.css';

createRoot(document.getElementById('root')).render(<React.StrictMode><BrowserRouter><AppProvider initialDemo={import.meta.env.VITE_DATA_MODE === 'demo'}><AppRoutes/></AppProvider></BrowserRouter></React.StrictMode>);
