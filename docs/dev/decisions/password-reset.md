# Password reset

Decisions made for roadmap item 13, password reset (#395).

## 2026-11-28: the reset link, two-factor, and forgotten passwords

**Decided:** 2026-11-28, by Matthew. **Status:** accepted.

**The questions:** an admin could already type a new password for someone in Admin → Users. For the new one-time reset link: how long should it last, what should it do to two-factor sign-in, should the typed password stay, and what should the sign-in page offer someone who forgot their password, given that the server has no way to send email?

**Options considered:**
- How long a link lasts: 1 hour; 24 hours; 7 days; the admin picks for each link.
- Two-factor: keep it on; the admin chooses for each link; always switch it off.
- The admin's typed password: keep both ways; replace it with the link (a breaking change for scripts that set passwords).
- Forgot password: a note saying to ask the admin; a request the admin sees in Admin → Users; nothing on the sign-in page; something else.

**The decision:**
- **How long:** the admin picks 1 hour, 24 hours or 7 days when making the link, with 24 hours chosen to start.
- **Two-factor:** stays on. A link sets a password and nothing else, so signing in still needs the code. An admin can already switch someone's two-factor off on its own.
- **Typed password:** both ways stay. The link is the main way, and typing one is still there for an admin's own test users or when there's no way to send a link.
- **Forgot password** (Matthew's own answer, not one of the options): someone with two-factor sign-in may reset their own password with their email and an authenticator code. An admin switches this on in settings, and it is off by default. When it's off, or the person has no two-factor, "Forgot password?" says to ask whoever runs the instance for a reset link.

**What it changes:** `POST /api/admin/users/{uid}/reset-link` (browser-session admin only), `POST /api/auth/reset-link/check` and `POST /api/auth/reset-link` (public, with a 256-bit token as the proof), `POST /api/auth/self-reset` (public, under the sign-in limits), `GET`/`PUT /api/admin/self-reset`, and `self_reset_enabled` in `/api/auth/config`. Schema 41 adds `password_reset_links`. Shipped in 1.102.0 (web 1.123.0).

**Set while building, not asked:**
- Any reset (by link, or your own with a code) does what an admin's typed reset already did: every browser is signed out and forgotten, and API tokens stop. A reset is for an account that may be in the wrong hands.
- A recovery code works for your own reset as well as an authenticator code, as it does when signing in.
- A wrong code, an email with no account, and an account without two-factor or disabled all get the same answer. Each counts as a failed sign-in, so the per-email-and-address limit, the wider limits and the per-person code limit all apply.
- A link stops working when it's used or expires, when the admin makes a newer one for the same person, when the password changes another way (the link keeps a fingerprint of the password it replaces), or when the person is disabled. Using it doesn't sign anyone in.
- The server returns only the token, and the web page builds the link from its own address, so the link is right behind any proxy. The token travels in the part of the address after `#`, which browsers never send to the server.
- The admin setting's footer says plainly that with it on, the code alone guards the account.
