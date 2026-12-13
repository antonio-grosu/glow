import { useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { Tabs, type Tab } from './Tabs';

type Page = 'clips' | 'upload' | 'perks';
const PAGES: Tab<Page>[] = [{ id: 'clips', label: 'Clipurile mele' }, { id: 'upload', label: 'Clip nou' }, { id: 'perks', label: 'Perks' }];

function Example() {
  const [page, setPage] = useState<Page>('clips');
  return <Tabs label="Pagini" tabs={PAGES} selected={page} onSelect={setPage}>{`panou ${page}`}</Tabs>;
}

afterEach(cleanup);

const selectedTab = () => screen.getAllByRole('tab').find((tab) => tab.getAttribute('aria-selected') === 'true')!;

describe('Tabs', () => {
  it('shows the selected tab in one tab stop, its panel labelled by it', () => {
    render(<Example />);
    expect(screen.getByRole('tablist', { name: 'Pagini' })).toBeTruthy();
    expect(screen.getAllByRole('tab').map((tab) => tab.tabIndex)).toEqual([0, -1, -1]);
    expect(screen.getByRole('tabpanel', { name: 'Clipurile mele' }).textContent).toBe('panou clips');
  });

  it('selects on click', () => {
    render(<Example />);
    fireEvent.click(screen.getByRole('tab', { name: 'Perks' }));
    expect(selectedTab().textContent).toBe('Perks');
    expect(screen.getByRole('tabpanel', { name: 'Perks' }).textContent).toBe('panou perks');
  });

  it('moves and selects with the arrow keys (wrapping), Home and End, and keeps focus on the selected tab', () => {
    render(<Example />);
    screen.getByRole('tab', { name: 'Clipurile mele' }).focus();
    const press = (key: string) => fireEvent.keyDown(document.activeElement!, { key });
    press('ArrowRight');
    expect(selectedTab().textContent).toBe('Clip nou');
    expect(document.activeElement).toBe(selectedTab());
    press('ArrowLeft');
    press('ArrowLeft');
    expect(selectedTab().textContent).toBe('Perks');
    press('Home');
    expect(selectedTab().textContent).toBe('Clipurile mele');
    press('End');
    expect(selectedTab().textContent).toBe('Perks');
    expect(document.activeElement).toBe(selectedTab());
    expect(screen.getAllByRole('tab').map((tab) => tab.tabIndex)).toEqual([-1, -1, 0]);
  });
});
