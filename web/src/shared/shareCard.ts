/**
 * The story-sized share card of an unlocked perk (US-19): 1080 × 1920 PNG drawn on a canvas, with the mascot, the
 * perk, the glow level, the festival's name and accent colour and "făcut cu GLOW". The background and the text are fixed
 * (dark and white), so every festival's card can be read: only the accent (each festival's bright first colour) varies. A DEMO perk's card is watermarked
 * "DEMO", so it can never pass for a real festival perk.
 */
import { FESTIVAL, type FestivalId } from './data';

export const CARD_W = 1080;
export const CARD_H = 1920;
const BACKGROUND_TOP = '#12142a';
const BACKGROUND_BOTTOM = '#05060c';
const TEXT = '#ffffff';

export interface ShareCard { perkId: string; title: string; level: string; festival: FestivalId; demo: boolean }

type Ctx = Pick<CanvasRenderingContext2D, 'fillStyle' | 'font' | 'textAlign' | 'globalAlpha' | 'fillRect' | 'fillText' | 'measureText' |
  'createLinearGradient' | 'createRadialGradient' | 'drawImage' | 'save' | 'restore' | 'translate' | 'rotate'>;

/** The words of `text` in lines no wider than `width` at the current font. */
export function wrapLines(ctx: Pick<Ctx, 'measureText'>, text: string, width: number): string[] {
  const lines: string[] = [];
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const last = lines[lines.length - 1];
    if (last && ctx.measureText(`${last} ${word}`).width <= width) lines[lines.length - 1] = `${last} ${word}`;
    else lines.push(word);
  }
  return lines;
}

export function drawShareCard(ctx: Ctx, card: ShareCard, mascot: CanvasImageSource | null): void {
  const festival = FESTIVAL[card.festival];
  const accent = festival.colors[0];
  const background = ctx.createLinearGradient(0, 0, 0, CARD_H);
  background.addColorStop(0, BACKGROUND_TOP);
  background.addColorStop(1, BACKGROUND_BOTTOM);
  ctx.fillStyle = background;
  ctx.fillRect(0, 0, CARD_W, CARD_H);
  const glow = ctx.createRadialGradient(CARD_W / 2, 700, 40, CARD_W / 2, 700, 620);
  glow.addColorStop(0, accent);
  glow.addColorStop(1, 'transparent');
  ctx.globalAlpha = 0.35;
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, CARD_W, CARD_H);
  ctx.globalAlpha = 1;
  if (mascot) ctx.drawImage(mascot, CARD_W / 2 - 260, 380, 520, 520);

  ctx.textAlign = 'center';
  ctx.fillStyle = accent;
  ctx.font = '600 44px sans-serif';
  ctx.fillText('AI DEBLOCAT', CARD_W / 2, 1030);
  ctx.fillStyle = TEXT;
  ctx.font = '800 92px sans-serif';
  wrapLines(ctx, card.title, CARD_W - 160).forEach((line, i) => ctx.fillText(line, CARD_W / 2, 1150 + i * 104));
  ctx.font = '500 48px sans-serif';
  ctx.fillText(`Nivel: ${card.level}`, CARD_W / 2, 1520);
  ctx.fillStyle = accent;
  ctx.fillText(festival.name, CARD_W / 2, 1600);
  ctx.fillStyle = TEXT;
  ctx.globalAlpha = 0.7;
  ctx.font = '500 40px sans-serif';
  ctx.fillText('făcut cu GLOW', CARD_W / 2, 1820);
  ctx.globalAlpha = 1;

  if (card.demo) {
    ctx.save();
    ctx.translate(CARD_W / 2, CARD_H / 2);
    ctx.rotate(-Math.PI / 6);
    ctx.globalAlpha = 0.28;
    ctx.fillStyle = '#ffd36b';
    ctx.font = '900 300px sans-serif';
    ctx.fillText('DEMO', 0, 100);
    ctx.restore();
    ctx.fillStyle = '#ffd36b';
    ctx.font = '600 36px sans-serif';
    ctx.fillText('DEMO · nu e valabil la festival', CARD_W / 2, 1700);
  }
}

function loadImage(src: string): Promise<HTMLImageElement | null> {
  return new Promise((resolve) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => resolve(null);
    image.src = src;
  });
}

/** The card as a PNG. Without the mascot's picture the card is drawn without it. */
export async function renderShareCard(card: ShareCard, mascotSrc: string): Promise<Blob> {
  const canvas = document.createElement('canvas');
  canvas.width = CARD_W;
  canvas.height = CARD_H;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('canvas 2D is not available');
  drawShareCard(ctx, card, await loadImage(mascotSrc));
  return new Promise((resolve, reject) => canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('the card could not be drawn'))), 'image/png'));
}

export type Shared = 'shared' | 'cancelled' | 'downloaded';

/**
 * The phone's share sheet with the picture; without one that takes files, or when the browser refuses it because drawing
 * the card took longer than the tap that asked for it (NotAllowedError, e.g. Safari), a download.
 */
export async function shareOrDownload(blob: Blob, fileName: string, title: string): Promise<Shared> {
  const file = new File([blob], fileName, { type: 'image/png' });
  if (navigator.canShare?.({ files: [file] })) {
    try {
      await navigator.share({ files: [file], title });
      return 'shared';
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') return 'cancelled';
      if (!(error instanceof DOMException && error.name === 'NotAllowedError')) throw error;
    }
  }
  const url = URL.createObjectURL(blob);
  const link = Object.assign(document.createElement('a'), { href: url, download: fileName });
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return 'downloaded';
}

export const shareFileName = (card: Pick<ShareCard, 'festival' | 'perkId'>) => `GLOW_${card.festival}_${card.perkId}.png`;
