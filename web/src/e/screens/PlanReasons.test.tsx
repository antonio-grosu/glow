import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { PlanReasons } from './PlanReasons';
import { fetchPlanReport } from '../../shared/plan';

vi.mock('../../shared/plan', () => ({ fetchPlanReport: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe('De ce așa', () => {
  it.each(['llm', 'rules'] as const)('shows reasons from %s with the right label', async (used) => {
    vi.mocked(fetchPlanReport).mockResolvedValue({ used, reasons: ['Vocea ta rămâne.', 'Tai pe beat.'] });
    render(<PlanReasons runId="clip" />);
    expect(await screen.findByRole('region', { name: 'De ce așa' })).toBeTruthy();
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
    expect(Boolean(screen.queryByText('plan din reguli'))).toBe(used === 'rules');
  });
  it('does not invent reasons for an older run', async () => {
    vi.mocked(fetchPlanReport).mockResolvedValue(null);
    const { container } = render(<PlanReasons runId="old" />);
    await vi.waitFor(() => expect(fetchPlanReport).toHaveBeenCalledWith('old'));
    expect(container.textContent).toBe('');
  });
  it('lets the fan retry a report failure without blocking the clip', async () => {
    vi.mocked(fetchPlanReport).mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({ used: 'rules', reasons: ['Vocea ta rămâne.', 'Tai pe beat.'] });
    render(<PlanReasons runId="clip" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Încearcă din nou' }));
    expect(await screen.findByText('Vocea ta rămâne.')).toBeTruthy();
  });
});
