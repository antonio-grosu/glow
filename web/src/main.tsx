import { createRoot } from 'react-dom/client';
import '@fontsource-variable/archivo/wdth.css';
import '@fontsource-variable/space-grotesk';
import '@fontsource/jetbrains-mono/400.css';
import '@fontsource/jetbrains-mono/600.css';
import './e/e.css';
import './e/core/core.css';
import { App } from './e/App';
import { MascotHost } from './e/mascot/MascotHost';

createRoot(document.getElementById('root')!).render(<><App /><MascotHost /></>);
