# Setting up GLOW's TikTok developer app

GLOW uses TikTok for two read-only things (US-06, BE-08 in [the plan](planning/user-stories-plan.md)):

- the fan signs in with TikTok once ("Conectează TikTok");
- GLOW reads the stats of that fan's own public videos: views, likes, comments and shares.

GLOW never posts to TikTok, and never asks for a posting permission.

This guide was written from TikTok's developer documentation as read on 2026-12-12; the links are at the end. TikTok
changes its portal from time to time, so if a screen looks different, trust the portal.

---

## What you need before you start

| Item | Notes |
| --- | --- |
| A TikTok developer account | Sign up at [developers.tiktok.com](https://developers.tiktok.com/) with an email. TikTok says an **organization** is "highly recommended but not required": create one for the team or the festival and register the app under it, not under a personal account. |
| GLOW running on your domain with HTTPS | The redirect address must be `https`. The team already has a domain. |
| Three public pages on that domain | The website (the real GLOW app; TikTok's review rejects a site that is only a landing or login page), a **Terms of Service** page and a **Privacy Policy** page. The terms are US-17 (Q19 in the plan: who writes them). |
| An app icon | 1024 × 1024 px, JPEG or PNG, at most 5 MB. |
| Up to 10 TikTok accounts for testing | The team's own accounts, for the sandbox (step 4). |

---

## Step 1 · Create the app

1. On developers.tiktok.com, open **Manage apps** and create a new app under the team's organization.
2. Fill **Basic information**: app icon, app name ("GLOW"), category, and description (draft below).
3. Under **Platforms**, choose **Web** and enter the official website URL: `https://<your-domain>`.
4. Add the Terms of Service URL and the Privacy Policy URL.

## Step 2 · Add the products and scopes

Add two products:

| Product | Why GLOW needs it | Scope |
| --- | --- | --- |
| **Login Kit** | The fan signs in with TikTok and authorises GLOW | `user.info.basic` (read the fan's profile name) |
| **Display API** | Read the fan's own public videos and their stats | `video.list` ("Read a user's public videos on TikTok") |

Add nothing else. TikTok's review asks you to remove unused products and scopes.

## Step 3 · Register the redirect address

In the **Login Kit** settings, add the redirect URI:

```
https://<your-domain>/api/tiktok/callback
```

TikTok's rules for web redirect URIs:

- absolute, starting with `https`;
- static: no query string (`?…`) and no fragment (`#…`); GLOW passes its own data in the OAuth `state` instead;
- at most 10 URIs, each under 512 characters.

`localhost` is not allowed for web apps. To test from a laptop, use the server's domain, or a staging subdomain registered
as a second redirect URI.

## Step 4 · Create a sandbox and add the team's accounts

The sandbox lets you test **without TikTok's app review**. It is what the hackathon demo uses.

1. In **Manage apps**, select the app and switch the toggle to **Sandbox**.
2. Click **Create Sandbox**, give it a name, and clone the app's configuration.
3. Make sure Login Kit and Display API are added, then click **Apply changes**.
4. Under **Sandbox settings → Target users**, add up to **10** TikTok accounts. You must sign in to each account to add it.

In the sandbox, URL verification is needed only for the Content Posting API, which GLOW does not use.

## Step 5 · Put the keys on the server, and nowhere else

1. Copy the **client key** and **client secret** that the portal shows for the environment you use (sandbox or production).
2. Put them in the server's git-ignored env file as `TIKTOK_CLIENT_KEY` and `TIKTOK_CLIENT_SECRET`, next to `GLOW_SECRET` (the key that encrypts the fans' TikTok tokens, BE-08).
3. Never commit them, and never paste them into chat, tickets or pull requests. If a secret leaks, generate a new one in the portal.

## Step 6 · Test the whole flow

With BE-08 and FE-06 built, sign in to GLOW with a test account, then:

1. Tap "Conectează TikTok" and sign in with one of the sandbox's target accounts.
2. Link a public post **from that same TikTok account** to a GLOW clip (US-04).
3. Check that the post becomes "verificat" and that its numbers are real (labelled "TikTok", not "simulat").
4. Link a post from a different account: it must stay "neverificat".
5. Disconnect: the tokens are deleted and the numbers go back to simulated.

What GLOW calls, for reference (BE-08):

- `POST https://open.tiktokapis.com/v2/video/query/?fields=id,view_count,like_count,comment_count,share_count`
- Body: `{"filters": {"video_ids": [up to 20 ids]}}`, with `Authorization: Bearer <the fan's token>`.
- `view_count` is an int64; `like_count`, `comment_count` and `share_count` are int32.
- Only videos that belong to the authorised fan come back. That is how GLOW verifies ownership.

---

## Step 7 · App review, for real fans (after the hackathon)

The sandbox stops at 10 accounts. For every fan to connect, TikTok must approve the app:

1. **Verify the URLs:** the Terms of Service URL, the Privacy Policy URL and the website URL, either by domain or by URL prefix (uploading a signature file).
2. **Explain each product and scope separately:** drafts are below.
3. **Record a demo video** of the whole flow: up to 5 videos, 50 MB each. Until the app is approved, the video must use the sandbox. The domain in the video must match the website URL.
4. **Make sure the site is the finished product.** TikTok does not approve apps that are still in development, or sites that are only a landing or login page.
5. **Submit.** TikTok states no review time, so do not plan the hackathon demo around an approval.

---

## Draft texts for the portal

**App description**

> GLOW turns fans' festival videos into clips edited in the festival's style. Fans post the clips themselves on TikTok
> and link the post in GLOW, so they can follow its views, likes, comments and shares in one place. GLOW only reads the
> stats of the fan's own public videos; it never posts or changes anything on TikTok.

**Login Kit (`user.info.basic`)**

> Fans tap "Connect TikTok" in GLOW and sign in with TikTok. We use the profile name to show which TikTok account is
> connected. Fans can disconnect at any time, which deletes the stored tokens.

**Display API (`video.list`)**

> After a fan links one of their TikTok posts to a GLOW clip, we call `/v2/video/query/` with that video's id to read its
> view, like, comment and share counts and show them to the fan. The query only returns videos that belong to the
> connected fan, which is how we confirm that a linked post is really theirs. We read stats every 15 minutes for posts
> linked in the last 30 days, in batches of at most 20 ids.

---

## Checklist

| Done | Item |
| --- | --- |
| ☐ | Developer account, under an organization |
| ☐ | App created: icon, name, category, description, website URL, Terms and Privacy URLs |
| ☐ | Login Kit and Display API added; scopes `user.info.basic` and `video.list` only |
| ☐ | Redirect URI `https://<your-domain>/api/tiktok/callback` registered |
| ☐ | Sandbox created; the team's accounts added as target users (≤ 10) |
| ☐ | Client key and secret in the server's env file, not in git |
| ☐ | Step 6 test passed with a target account |
| ☐ | Token lifetimes read on TikTok's "Manage User Access Tokens" page (not covered here) |
| ☐ | Later: URLs verified, demo video recorded, app submitted for review |

---

## Sources (TikTok for Developers, read 2026-12-12)

- [Create an app](https://developers.tiktok.com/doc/getting-started-create-an-app)
- [Add a sandbox](https://developers.tiktok.com/docs/en/add-a-sandbox)
- [App review guidelines](https://developers.tiktok.com/docs/en/app-review-guidelines)
- [Login Kit for Web](https://developers.tiktok.com/docs/en/login-kit-web)
- [Display API overview](https://developers.tiktok.com/docs/en/display-api-overview)
- [Query videos (v2)](https://developers.tiktok.com/docs/en/tiktok-api-v2-video-query)
- [Manage user access tokens](https://developers.tiktok.com/docs/en/login-kit-manage-user-access-tokens)
