import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { User } from '../../shared/auth';
import { getState, setState } from '../../shared/store';
import { mustAcceptTerms, type Terms as TermsText } from '../../shared/terms';
import { Login } from './Login';
import { Markdown, Terms } from './Terms';

// The screens' frame only: the 3D universe needs WebGL, which jsdom does not have.
vi.mock('../App', () => ({ useUniverse: () => null, SkinSwitch: () => null, Hud: ({ children }: { children: ReactNode }) => <section>{children}</section> }));

const V1 = '2026-12-12';
const V2 = '2027-01-15';
const SUMMARY = 'Orice clip făcut de GLOW poate fi folosit de festival (repostat, cu creditare)';
const termsOf = (version: string): TermsText => ({ version, title: 'Termenii și condițiile GLOW', summary: SUMMARY, text_md: `## Versiunea ${version}\n\nText.`, draft: true });
const fan = (accepted: string | null, current: string): User => ({ id: 'u_1', role: 'fan', display_name: null, email_masked: 'a•••@gmail.com', terms: { current_version: current, accepted_version: accepted } });
const json = (status: number, body?: unknown) => new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const fetchMock = vi.fn<typeof fetch>();
/** Answers by "METHOD path", each with a queue of answers; the last one repeats. */
function serve(answers: Record<string, Response[]>) {
  fetchMock.mockImplementation(async (url, init) => {
    const queue = answers[`${init?.method ?? 'GET'} ${String(url)}`];
    if (!queue) throw new Error(`unexpected ${String(url)}`);
    return (queue.length > 1 ? queue.shift()! : queue[0]).clone();
  });
}
const sent = (path: string) => fetchMock.mock.calls.filter(([url, init]) => url === path && init?.method === 'POST').map(([, init]) => JSON.parse(String(init!.body)));

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock);
  sessionStorage.clear();
  location.hash = '#/login';
  setState({ user: null, authChecked: true, demo: false });
});
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.unstubAllGlobals(); });

describe('the Markdown renderer', () => {
  it('shows HTML in the text as characters, never as elements', () => {
    const { container } = render(<Markdown text={'## <img src=x onerror="alert(1)">\n\n<script>alert(1)</script> **<b>gros</b>**\n\n- <a href="javascript:alert(1)">x</a>'} />);
    expect(container.querySelector('script, img, b, a, [onerror]')).toBeNull();
    expect(container.querySelector('h2')!.textContent).toBe('<img src=x onerror="alert(1)">');
    expect(container.querySelector('p')!.textContent).toBe('<script>alert(1)</script> <b>gros</b>');
    expect(container.querySelector('strong')!.textContent).toBe('<b>gros</b>');
    expect(container.querySelector('li')!.textContent).toBe('<a href="javascript:alert(1)">x</a>');
  });

  it('draws headings, lists and quotes', () => {
    const { container } = render(<Markdown text={'> **Ciornă**\n\n# Unu\n\n### Trei\n\n1. a\n2. b'} />);
    expect(container.querySelector('blockquote strong')!.textContent).toBe('Ciornă');
    expect([...container.querySelectorAll('h2, h3')].map((h) => h.tagName)).toEqual(['H2', 'H3']);
    expect(container.querySelectorAll('ol li')).toHaveLength(2);
  });
});

describe('the sign-up form', () => {
  const STRONG = 'plaja-la-mare-2027';
  const create = () => screen.getByRole('button', { name: 'Creează cont' });
  /** Login lands after its 850 ms animation; waiting for it also keeps that timer out of the next test. */
  const signedIn = (user: User) => waitFor(() => expect(getState().user).toEqual(user), { timeout: 2000 });
  async function fillSignUp() {
    render(<Login />);
    fireEvent.click(screen.getByRole('tab', { name: 'Creează cont' }));
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'nou@glow.ro' } });
    fireEvent.change(screen.getByLabelText('Parola'), { target: { value: STRONG } });
    return screen.findByRole('checkbox', { name: 'Accept termenii' });
  }

  it('shows the summary, marks the draft, and cannot create the account without the box', async () => {
    serve({ 'GET /api/terms': [json(200, termsOf(V1))] });
    const box = await fillSignUp();
    expect(screen.getByText(SUMMARY)).toBeTruthy();
    expect(screen.getByText('Ciornă')).toBeTruthy();
    expect(screen.getByRole('link', { name: /Citește termenii întregi/ }).getAttribute('href')).toBe('#/terms');
    expect(create()).toHaveProperty('disabled', true);
    fireEvent.submit(create().closest('form')!);
    expect(sent('/api/auth/signup')).toEqual([]);
    fireEvent.click(box);
    expect(create()).toHaveProperty('disabled', false);
    fireEvent.click(box);
    expect(create()).toHaveProperty('disabled', true);
  });

  it('sends the version of the terms ticked', async () => {
    serve({ 'GET /api/terms': [json(200, termsOf(V1))], 'POST /api/auth/signup': [json(201, { user: fan(V1, V1) })] });
    fireEvent.click(await fillSignUp());
    fireEvent.click(create());
    await waitFor(() => expect(sent('/api/auth/signup')).toEqual([{ email: 'nou@glow.ro', password: STRONG, display_name: null, terms_version: V1 }]));
    await signedIn(fan(V1, V1));
  });

  it('reloads the terms and asks again when they changed while the form was open (409)', async () => {
    serve({
      'GET /api/terms': [json(200, termsOf(V1)), json(200, termsOf(V2))],
      'POST /api/auth/signup': [json(409, { code: 'not_current_version', detail: 'accept the current terms' }), json(201, { user: fan(V2, V2) })],
    });
    fireEvent.click(await fillSignUp());
    fireEvent.click(create());
    expect((await screen.findByRole('alert')).textContent).toBe('Termenii s-au schimbat între timp. Citește versiunea nouă și acceptă-o.');
    const box = await screen.findByRole('checkbox', { name: 'Accept termenii' });
    expect(box).toHaveProperty('checked', false);
    expect(create()).toHaveProperty('disabled', true);
    expect(fetchMock.mock.calls.filter(([url]) => url === '/api/terms')).toHaveLength(2);
    fireEvent.click(box);
    fireEvent.click(create());
    await waitFor(() => expect(sent('/api/auth/signup').map((body) => body.terms_version)).toEqual([V1, V2]));
    await signedIn(fan(V2, V2));
  });

  it('unticks the box when the fan leaves sign-up and the terms change meanwhile', async () => {
    serve({ 'GET /api/terms': [json(200, termsOf(V1)), json(200, termsOf(V2))], 'POST /api/auth/signup': [json(201, { user: fan(V2, V2) })] });
    fireEvent.click(await fillSignUp());
    expect(create()).toHaveProperty('disabled', false);
    fireEvent.click(screen.getByRole('tab', { name: 'Intră' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Creează cont' }));
    await waitFor(() => expect(fetchMock.mock.calls.filter(([url]) => url === '/api/terms')).toHaveLength(2));
    const box = await screen.findByRole('checkbox', { name: 'Accept termenii' });
    expect(box).toHaveProperty('checked', false);
    expect(create()).toHaveProperty('disabled', true);
    fireEvent.click(box);
    fireEvent.click(create());
    await waitFor(() => expect(sent('/api/auth/signup').map((body) => body.terms_version)).toEqual([V2]));
    await signedIn(fan(V2, V2));
  });

  it('says under the box, while it is unticked, why the account cannot be created yet', async () => {
    serve({ 'GET /api/terms': [json(200, termsOf(V1))] });
    const box = await fillSignUp();
    const hint = screen.getByText('Bifează ca să poți crea contul');
    expect(box.getAttribute('aria-describedby')).toBe(`terms-summary ${hint.id}`);
    expect(create().getAttribute('aria-describedby')).toBe(hint.id);
    fireEvent.click(box);
    expect(screen.queryByText('Bifează ca să poți crea contul')).toBeNull();
    expect(box.getAttribute('aria-describedby')).toBe('terms-summary');
    expect(create().getAttribute('aria-describedby')).toBeNull();
  });

  it('cannot be ticked while the terms do not load, and offers to try again', async () => {
    serve({ 'GET /api/terms': [json(502, { detail: 'down' }), json(200, termsOf(V1))] });
    render(<Login />);
    fireEvent.click(screen.getByRole('tab', { name: 'Creează cont' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Nu am putut încărca termenii.');
    expect(screen.queryByRole('checkbox')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Încearcă din nou' }));
    expect(await screen.findByRole('checkbox', { name: 'Accept termenii' })).toBeTruthy();
  });

  it('links to the terms from sign-in, in a new tab so what was typed stays', () => {
    render(<Login />);
    const link = screen.getByRole('link', { name: 'Termenii GLOW (tab nou)' });
    expect(link.getAttribute('href')).toBe('#/terms');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener');
  });
});

describe('#/terms', () => {
  it('shows the summary, then the text, with the draft banner, and no Accept when signed out', async () => {
    serve({ 'GET /api/terms': [json(200, termsOf(V1))] });
    render(<Terms gate={false} />);
    expect((await screen.findByRole('heading', { level: 1 })).textContent).toBe('Termenii și condițiile GLOW');
    expect(screen.getByRole('note').textContent).toContain('neverificat juridic');
    expect(screen.getByText(SUMMARY)).toBeTruthy();
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe(`Versiunea ${V1}`);
    expect(screen.getByText(/12 decembrie 2026/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Accept' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Înapoi la intrare' }).getAttribute('href')).toBe('#/login');
  });

  it('shows no draft banner once the text is final', async () => {
    serve({ 'GET /api/terms': [json(200, { ...termsOf(V1), draft: false })] });
    render(<Terms gate={false} />);
    await screen.findByRole('heading', { level: 1 });
    expect(screen.queryByRole('note')).toBeNull();
  });
});

describe('the terms first, after a new version', () => {
  it('says they changed, and Accept opens the app again', async () => {
    setState({ user: fan(V1, V2) });
    serve({ 'GET /api/terms': [json(200, termsOf(V2))], 'POST /api/terms/accept': [json(204)] });
    render(<Terms gate />);
    const ask = screen.getByText(/Termenii GLOW s-au schimbat/);
    expect(await screen.findByRole('note')).toBeTruthy();
    expect(screen.getByRole('heading', { level: 1 }).getAttribute('aria-describedby')).toBe(ask.id);
    fireEvent.click(screen.getByRole('button', { name: 'Accept' }));
    await waitFor(() => expect(mustAcceptTerms(getState().user)).toBe(false));
    expect(sent('/api/terms/accept')).toEqual([{ version: V2 }]);
  });

  it('reloads and asks again when the version changed meanwhile (409)', async () => {
    setState({ user: fan(V1, V2) });
    serve({ 'GET /api/terms': [json(200, termsOf(V2)), json(200, termsOf('2027-02-01'))], 'POST /api/terms/accept': [json(409, { code: 'not_current_version', detail: 'x' })] });
    render(<Terms gate />);
    await screen.findByRole('heading', { level: 1 });
    fireEvent.click(screen.getByRole('button', { name: 'Accept' }));
    expect((await screen.findByRole('alert')).textContent).toBe('Termenii s-au schimbat între timp. Citește versiunea nouă și acceptă-o.');
    expect(await screen.findByText(/1 februarie 2027/)).toBeTruthy();
    expect(mustAcceptTerms(getState().user)).toBe(true);
  });

  it('sends the fan to sign in when the session ended before Accept (401)', async () => {
    location.hash = '#/terms';
    setState({ user: fan(V1, V2) });
    serve({ 'GET /api/terms': [json(200, termsOf(V2))], 'POST /api/terms/accept': [json(401, { code: 'not_signed_in', detail: 'sign in first' })] });
    render(<Terms gate />);
    await screen.findByRole('heading', { level: 1 });
    fireEvent.click(screen.getByRole('button', { name: 'Accept' }));
    await waitFor(() => expect(getState().user).toBeNull());
    expect(location.hash).toBe('#/login');
  });

  it('sends the fan to sign in when the terms answer 401 while they are asked', async () => {
    location.hash = '#/terms';
    setState({ user: fan(V1, V2) });
    serve({ 'GET /api/terms': [json(401, { code: 'not_signed_in', detail: 'sign in first' })] });
    render(<Terms gate />);
    await waitFor(() => expect(getState().user).toBeNull());
    expect(location.hash).toBe('#/login');
  });

  it('lets the fan leave instead', async () => {
    setState({ user: fan(null, V2) });
    serve({ 'GET /api/terms': [json(200, termsOf(V2))], 'POST /api/auth/logout': [json(204)] });
    render(<Terms gate />);
    expect(screen.getByText('Ca să continui, acceptă termenii GLOW.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Ieși din cont' }));
    await waitFor(() => expect(getState().user).toBeNull());
    expect(location.hash).toBe('#/login');
  });
});
