import React from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { AppProvider, startsInDemo } from './contexts/AppContext';
import AppRoutes from './routes/AppRoutes';
import './styles/app.css';
import './styles/preferences.css';

createRoot(document.getElementById('root')).render(<React.StrictMode><BrowserRouter><AppProvider initialDemo={startsInDemo(import.meta.env.VITE_DATA_MODE, window.location.pathname)}><AppRoutes/></AppProvider></BrowserRouter></React.StrictMode>);
