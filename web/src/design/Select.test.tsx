import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Select } from './Select';

afterEach(cleanup);

describe('Select', () => {
  it('is named by its label and passes its value and changes through', () => {
    const onChange = vi.fn();
    render(<Select label="Festival" value="galaxia" onChange={onChange}><option value="beachplease">Beach, Please!</option><option value="galaxia">Galaxia</option></Select>);
    const select = screen.getByRole('combobox', { name: 'Festival' }) as HTMLSelectElement;
    expect(select.value).toBe('galaxia');
    fireEvent.change(select, { target: { value: 'beachplease' } });
    expect(onChange).toHaveBeenCalledTimes(1);
  });
});
