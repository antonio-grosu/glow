/**
 * GLOW's design system on one page (web/design.html, dev server only): every token and component in both festival
 * skins. The URL can preset the skin, for screenshots: ?skin=nibiru.
 */
import { createRoot } from 'react-dom/client';
import { useState } from 'react';
import '@fontsource-variable/archivo/wdth.css';
import '@fontsource-variable/space-grotesk';
import '@fontsource/jetbrains-mono/400.css';
import '@fontsource/jetbrains-mono/600.css';
import './preview.css';
import { Badge } from './Badge';
import { Button } from './Button';
import { Card } from './Card';
import { Dialog } from './Dialog';
import { EmptyState } from './EmptyState';
import { Input } from './Input';
import { SimulatedBadge } from './SimulatedBadge';
import { Tabs, type Tab } from './Tabs';

type Skin = 'bp' | 'nibiru';
const SKINS: Tab<Skin>[] = [{ id: 'bp', label: 'Beach, Please!' }, { id: 'nibiru', label: 'NIBIRU' }];
const COLORS = ['bg', 'surface', 'line', 'line-strong', 'text', 'muted', 'accent', 'accent-ink', 'success', 'warning', 'error'];
const TEXT_SIZES = ['2xl', 'xl', 'lg', 'md', 'sm', 'xs'];
const SPACES = ['half', '1', '2', '3', '4', '6', '8'];
const RADII = ['sm', 'md', 'lg', 'full'];
type Sample = 'clips' | 'upload';
const SAMPLE_TABS: Tab<Sample>[] = [{ id: 'clips', label: 'Clipurile mele' }, { id: 'upload', label: 'Clip nou' }];

function Tokens() {
  return (
    <>
      <h2 className="preview-section">Culori</h2>
      <div className="preview-grid">
        {COLORS.map((name) => (
          <div key={name} className="preview-swatch">
            <i style={{ background: `var(--color-${name})` }} />
            <span className="preview-token">--color-{name}</span>
          </div>
        ))}
      </div>
      <h2 className="preview-section">Tipografie</h2>
      {TEXT_SIZES.map((size, index) => (
        <div key={size} className="preview-type">
          <span className="preview-token">--text-{size}</span>
          <span style={{ fontSize: `var(--text-${size})`, fontFamily: index < 3 ? 'var(--font-display)' : 'var(--font-text)', fontWeight: index < 3 ? 700 : 400 }}>
            {index < 3 ? 'Drop-ul la Yeat' : 'Clipul tău e gata de postat.'}
          </span>
        </div>
      ))}
      <p className="preview-row"><span className="preview-value">01:02:14</span><span className="preview-token">--font-mono, doar pentru cifre și timpi</span></p>
      <h2 className="preview-section">Spațiere</h2>
      {SPACES.map((step) => (
        <div key={step} className="preview-space">
          <span className="preview-token">--space-{step}</span>
          <i style={{ width: `var(--space-${step})` }} />
        </div>
      ))}
      <h2 className="preview-section">Colțuri</h2>
      <div className="preview-row">
        {RADII.map((radius) => (
          <div key={radius}>
            <div className="preview-radius" style={{ borderRadius: `var(--radius-${radius})` }} />
            <span className="preview-token">--radius-{radius}</span>
          </div>
        ))}
      </div>
    </>
  );
}

function Components() {
  const [sample, setSample] = useState<Sample>('clips');
  const [dialogOpen, setDialogOpen] = useState(false);
  return (
    <>
      <h2 className="preview-section">Button</h2>
      <div className="preview-row">
        <Button>GLOW it</Button>
        <Button variant="secondary">Alege alt clip</Button>
        <Button variant="quiet">Anulează</Button>
        <Button disabled>Se încarcă…</Button>
      </div>
      <h2 className="preview-section">Input</h2>
      <div className="preview-grid">
        <Input label="Email" type="email" placeholder="nume@exemplu.ro" />
        <Input label="Parola" type="password" hint="Cel puțin 8 caractere." />
        <Input label="Link TikTok" defaultValue="tiktok.com/abc" error="Acesta nu e un link TikTok." />
      </div>
      <h2 className="preview-section">Card, Badge și SimulatedBadge</h2>
      <div className="preview-grid">
        <Card heading="fan_01.mp4">
          <p className="preview-row"><Badge tone="success">Gata</Badge><Badge tone="accent">Nou</Badge></p>
          <p className="preview-row"><span className="preview-value">12.400</span><span>vizualizări</span><SimulatedBadge /></p>
        </Card>
        <Card heading="Toate tonurile">
          <p className="preview-row">
            <Badge>Neutru</Badge><Badge tone="accent">Accent</Badge><Badge tone="success">Reușit</Badge><Badge tone="warning">Atenție</Badge><Badge tone="error">Eroare</Badge>
          </p>
        </Card>
      </div>
      <h2 className="preview-section">Tabs</h2>
      <Tabs label="Exemplu" tabs={SAMPLE_TABS} selected={sample} onSelect={setSample}>
        {sample === 'clips' ? 'Aici ar fi lista de clipuri.' : 'Aici ar fi încărcarea unui clip nou.'}
      </Tabs>
      <h2 className="preview-section">EmptyState</h2>
      <Card>
        <EmptyState title="Niciun clip încă" action={<Button>Clip nou</Button>}>Încarcă un clip filmat la concert și GLOW îl editează în stilul festivalului.</EmptyState>
      </Card>
      <h2 className="preview-section">Dialog</h2>
      <Button variant="secondary" onClick={() => setDialogOpen(true)}>Deschide dialogul</Button>
      <Dialog
        open={dialogOpen}
        title="Ștergi clipul?"
        onClose={() => setDialogOpen(false)}
        actions={<><Button variant="quiet" onClick={() => setDialogOpen(false)}>Anulează</Button><Button onClick={() => setDialogOpen(false)}>Șterge</Button></>}
      >
        Clipul și editarea lui dispar din contul tău.
      </Dialog>
    </>
  );
}

function Preview() {
  const [skin, setSkin] = useState<Skin>(new URLSearchParams(location.search).get('skin') === 'nibiru' ? 'nibiru' : 'bp');
  return (
    <main className="preview" data-skin={skin}>
      <h1>GLOW design system</h1>
      <p className="preview-lead">Tokenurile și componentele din web/src/design, în ambele skinuri de festival.</p>
      <Tabs label="Skin" tabs={SKINS} selected={skin} onSelect={setSkin}>
        <Tokens />
        <Components />
      </Tabs>
    </main>
  );
}

createRoot(document.getElementById('root')!).render(<Preview />);
