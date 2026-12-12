/**
 * The TikTok post a fan made with their GLOW clip (BE-06, US-04). GLOW never posts: the fan posts the clip
 * themselves and pastes the link here. The link is checked the way the server checks it (glow/posts.py), so a paste
 * that cannot be a TikTok video is refused before anything is sent; the server still has the last word.
 */
import { apiFetch } from './api';
import type { FestivalId } from './data';

export interface Post {
  id: string;
  clip_id: string | null;
  origin: 'glow' | 'external';
  festival: FestivalId;
  platform: 'tiktok';
  url: string;
  video_id: string;
  author_name: string | null;
  title: string | null;
  thumbnail_url: string | null;
  verified: boolean;
  demo_verified: boolean;
  checked: boolean;
  status: 'active' | 'gone';
  linked_at: string;
}

const MAX_TEXT_CHARS = 2000;
const MAIN_HOSTS = ['tiktok.com', 'www.tiktok.com', 'm.tiktok.com'];
const SHORT_HOSTS = ['vm.tiktok.com', 'vt.tiktok.com'];
const VIDEO_PATH = /^\/@[A-Za-z0-9._]{1,64}\/video\/[0-9]{1,20}\/?$/;
const SHORT_CODE_PATH = /^\/[A-Za-z0-9]{3,32}\/?$/;
const MAIN_SHORT_PATH = /^\/t\/[A-Za-z0-9]{3,32}\/?$|^\/v\/[0-9]{1,20}(?:\.html)?\/?$/;
const URL_CHARS = "[A-Za-z0-9\\-._~:/?#\\[\\]@!$&()*+,;=%]";
const URL_IN_TEXT = new RegExp(`https?://${URL_CHARS}+|(?<![\\w.@/-])(?:(?:www|m|vm|vt)\\.)?tiktok\\.com/${URL_CHARS}*`, 'i');
const TRAILING_PUNCTUATION = /[.,;:!?)\]}'"»”’…]+$/;

/** The TikTok video link in a pasted text (a bare link or the app's share text), or null if there is none. */
export function tiktokLinkIn(text: string): string | null {
  if (text.length > MAX_TEXT_CHARS) return null;
  const match = URL_IN_TEXT.exec(text);
  if (!match) return null;
  const found = match[0].replace(TRAILING_PUNCTUATION, '');
  const withScheme = /^https?:\/\//i.test(found) ? found : `https://${found}`;
  let url: URL;
  try {
    url = new URL(withScheme);
  } catch {
    return null;
  }
  const host = url.hostname.toLowerCase();
  if (url.username || url.password || (url.port && url.port !== '80' && url.port !== '443')) return null;
  if (MAIN_HOSTS.includes(host) && (VIDEO_PATH.test(url.pathname) || MAIN_SHORT_PATH.test(url.pathname))) return found;
  if (SHORT_HOSTS.includes(host) && SHORT_CODE_PATH.test(url.pathname)) return found;
  return null;
}

export async function linkPost(clipId: string, text: string): Promise<Post> {
  const response = await apiFetch(`/api/clips/${encodeURIComponent(clipId)}/posts`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url: text }),
  });
  return response.json();
}

export async function unlinkPost(clipId: string, postId: string): Promise<void> {
  await apiFetch(`/api/clips/${encodeURIComponent(clipId)}/posts/${encodeURIComponent(postId)}`, { method: 'DELETE' });
}
