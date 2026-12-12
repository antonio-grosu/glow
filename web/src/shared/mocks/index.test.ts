import { describe, expect, it } from 'vitest';
import { answerFromMocks, matchPath, type MockRoute } from '.';

describe('matchPath', () => {
  it('reads the parameters', () => {
    expect(matchPath('/api/clips/:id/post', '/api/clips/c%201/post')).toEqual({ id: 'c 1' });
  });

  it('matches a path without parameters', () => {
    expect(matchPath('/api/clips', '/api/clips')).toEqual({});
  });

  it('refuses other paths', () => {
    expect(matchPath('/api/clips/:id', '/api/clips')).toBeNull();
    expect(matchPath('/api/clips/:id', '/api/runs/1')).toBeNull();
    expect(matchPath('/api/clips/:id', '/api/clips/1/post')).toBeNull();
  });
});

describe('answerFromMocks', () => {
  const routes: MockRoute[] = [
    { method: 'GET', path: '/api/clips/:id', answer: ({ params, query }) => ({ body: { id: params.id, page: query.get('page') } }) },
    { method: 'POST', path: '/api/clips/:id/post', answer: ({ body }) => ({ status: 400, body: { code: 'not_a_tiktok_video', sent: body } }) },
    { method: 'DELETE', path: '/api/clips/:id/post', answer: () => ({ status: 204 }) },
  ];

  it('answers a matching route with its params and query', async () => {
    const response = await answerFromMocks('/api/clips/c1?page=2', {}, routes);
    expect(response?.status).toBe(200);
    expect(await response?.json()).toEqual({ id: 'c1', page: '2' });
  });

  it('passes the JSON body and the status', async () => {
    const response = await answerFromMocks('/api/clips/c1/post', { method: 'post', body: JSON.stringify({ url: 'x' }) }, routes);
    expect(response?.status).toBe(400);
    expect(await response?.json()).toEqual({ code: 'not_a_tiktok_video', sent: { url: 'x' } });
  });

  it('answers without a body', async () => {
    const response = await answerFromMocks('/api/clips/c1/post', { method: 'DELETE' }, routes);
    expect(response?.status).toBe(204);
  });

  it('returns null when no route matches', async () => {
    expect(await answerFromMocks('/api/clips/c1', { method: 'PUT' }, routes)).toBeNull();
    expect(await answerFromMocks('/api/runs/r1', {}, routes)).toBeNull();
  });
});
