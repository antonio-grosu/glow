import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { Table } from './Table';

afterEach(cleanup);

describe('Table', () => {
  it('is a table named by its caption, with number cells marked for tabular figures', () => {
    render(
      <Table caption="Echipa">
        <thead><tr><th scope="col">Coleg</th><th scope="col" className="ds-num">De revizuit</th></tr></thead>
        <tbody><tr><th scope="row">Ana</th><td className="ds-num">4</td></tr></tbody>
      </Table>,
    );
    const table = screen.getByRole('table', { name: 'Echipa' });
    expect(table.className).toBe('ds-table');
    expect(screen.getByRole('cell', { name: '4' }).className).toBe('ds-num');
    expect(screen.getAllByRole('row').map((row) => row.textContent)).toEqual(['ColegDe revizuit', 'Ana4']);
  });
});
