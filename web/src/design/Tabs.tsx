import { useId, type KeyboardEvent, type ReactNode } from 'react';
import './components.css';

export interface Tab<Id extends string> { id: Id; label: string }

const STEP_BY_KEY: Record<string, (index: number, count: number) => number> = {
  ArrowRight: (index, count) => (index + 1) % count,
  ArrowLeft: (index, count) => (index - 1 + count) % count,
  Home: () => 0,
  End: (_, count) => count - 1,
};

/**
 * Tabs that switch what the panel below shows. The parent keeps the selected id and renders the selected tab's
 * content as children. Arrow keys, Home and End move between tabs and select them.
 */
export function Tabs<Id extends string>({ label, tabs, selected, onSelect, children }: { label: string; tabs: Tab<Id>[]; selected: Id; onSelect: (id: Id) => void; children: ReactNode }) {
  const baseId = useId();
  const tabId = (id: Id) => `${baseId}-tab-${id}`;
  const panelId = `${baseId}-panel`;

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = STEP_BY_KEY[event.key];
    if (!step) return;
    event.preventDefault();
    const next = tabs[step(tabs.findIndex((tab) => tab.id === selected), tabs.length)];
    onSelect(next.id);
    document.getElementById(tabId(next.id))?.focus();
  };

  return (
    <div>
      <div className="ds-tablist" role="tablist" aria-label={label} onKeyDown={onKeyDown}>
        {tabs.map((tab) => (
          <button key={tab.id} id={tabId(tab.id)} type="button" role="tab" className="ds-tab" aria-selected={tab.id === selected} aria-controls={panelId} tabIndex={tab.id === selected ? 0 : -1} onClick={() => onSelect(tab.id)}>
            {tab.label}
          </button>
        ))}
      </div>
      <div id={panelId} className="ds-tabpanel" role="tabpanel" aria-labelledby={tabId(selected)} tabIndex={0}>{children}</div>
    </div>
  );
}
