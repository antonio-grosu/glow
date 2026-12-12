import { afterEach, describe, expect, it, vi } from 'vitest';
import { CARD_H, CARD_W, drawShareCard, shareFileName, shareOrDownload, wrapLines, type ShareCard } from './shareCard';

function fakeContext() {
  const texts: string[] = [];
  const gradient = { addColorStop: vi.fn() };
  const ctx = {
    fillStyle: '', font: '', textAlign: 'left', globalAlpha: 1,
    fillRect: vi.fn(), fillText: vi.fn((text: string) => { texts.push(text); }), measureText: (text: string) => ({ width: text.length * 40 }),
    createLinearGradient: () => gradient, createRadialGradient: () => gradient, drawImage: vi.fn(),
    save: vi.fn(), restore: vi.fn(), translate: vi.fn(), rotate: vi.fn(),
  };
  const styles: string[] = [];
  ctx.fillText = vi.fn((text: string) => { texts.push(text); styles.push(String(ctx.fillStyle)); });
  return { ctx: ctx as unknown as Parameters<typeof drawShareCard>[0], texts, styles, raw: ctx };
}

const card: ShareCard = { perkId: 'bp-badge', title: 'Creator Beach, Please! 2027', level: 'Licurici', festival: 'beachplease', demo: false };

describe('the share card', () => {
  it.each(['beachplease', 'galaxia', 'nebulax', 'rockdays', 'stardust', 'zilelemarii', 'retrograde', 'kpopdays'] as const)('draws the title and the level in white on %s', (festival) => {
    const { ctx, texts, styles } = fakeContext();
    drawShareCard(ctx, { ...card, festival, title: 'Titlu' }, null);
    expect([styles[texts.indexOf('Titlu')], styles[texts.indexOf('Nivel: Licurici')]]).toEqual(['#ffffff', '#ffffff']);
  });

  it('is story-sized and shows the perk, the level, the festival and "făcut cu GLOW"', () => {
    const { ctx, texts, raw } = fakeContext();
    drawShareCard(ctx, card, null);
    expect([CARD_W, CARD_H]).toEqual([1080, 1920]);
    expect(raw.fillRect).toHaveBeenCalledWith(0, 0, 1080, 1920);
    expect(texts.join(' | ')).toContain('Creator Beach, Please!');
    expect(texts).toEqual(expect.arrayContaining(['Nivel: Licurici', 'Beach, Please!', 'făcut cu GLOW']));
    expect(texts.some((t) => t.includes('DEMO'))).toBe(false);
  });
  it('carries the DEMO watermark on a DEMO perk', () => {
    const { ctx, texts } = fakeContext();
    drawShareCard(ctx, { ...card, demo: true }, null);
    expect(texts).toEqual(expect.arrayContaining(['DEMO', 'DEMO · nu e valabil la festival']));
  });
  it('draws the mascot when its picture loaded, and goes on without it', () => {
    const { ctx, raw } = fakeContext();
    drawShareCard(ctx, card, {} as CanvasImageSource);
    expect(raw.drawImage).toHaveBeenCalledTimes(1);
  });
  it('wraps a long title by width, and names the file after the festival and the perk', () => {
    expect(wrapLines({ measureText: (t: string) => ({ width: t.length * 10 }) as TextMetrics }, 'unu doi trei patru', 80)).toEqual(['unu doi', 'trei', 'patru']);
    expect(shareFileName(card)).toBe('GLOW_beachplease_bp-badge.png');
  });
});

describe('sharing the card', () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
  const blob = new Blob(['png'], { type: 'image/png' });
  const stubShare = (share: () => Promise<void>) => vi.stubGlobal('navigator', { canShare: () => true, share: vi.fn(share) });
  const clicks = () => vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

  it('uses the share sheet when it takes files', async () => {
    stubShare(async () => {});
    expect(await shareOrDownload(blob, 'card.png', 'Perk')).toBe('shared');
  });
  it('says nothing when the fan closes the share sheet', async () => {
    stubShare(async () => { throw new DOMException('closed', 'AbortError'); });
    expect(await shareOrDownload(blob, 'card.png', 'Perk')).toBe('cancelled');
  });
  it('downloads when the browser refuses the share sheet after the tap', async () => {
    stubShare(async () => { throw new DOMException('no gesture', 'NotAllowedError'); });
    const click = clicks();
    expect(await shareOrDownload(blob, 'card.png', 'Perk')).toBe('downloaded');
    expect(click).toHaveBeenCalledTimes(1);
  });
  it('downloads without a share sheet', async () => {
    vi.stubGlobal('navigator', {});
    const click = clicks();
    expect(await shareOrDownload(blob, 'card.png', 'Perk')).toBe('downloaded');
    expect(click).toHaveBeenCalledTimes(1);
  });
});
