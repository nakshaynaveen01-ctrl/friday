# Real phone calls: setup (Plivo + Render)

Nothing here is done for you: you create the account, pass KYC, pay, and paste the keys into Render yourself.

## 1. Plivo account (in your Brave)
1. plivo.com, sign up with your email.
2. Complete India KYC for Voice with your Zenith Club registration certificate and GST certificate (Plivo says about 1 hour to 1 business day).
3. Phone Numbers, Buy Numbers: rent one Indian number with Voice. Load a small balance (e.g. Rs 500). You press every pay button.

## 2. Settings on Render (friday-tk9a, Environment)
| Name | Value |
|---|---|
| `PLIVO_AUTH_ID` | Auth ID from the Plivo console home |
| `PLIVO_AUTH_TOKEN` | Auth Token from the same place |
| `PLIVO_NUMBER` | your Plivo number, like `+91...` |
| `PLIVO_WEBHOOK_SECRET` | a long random string you make up (PowerShell: `[guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")`) |

`GOOGLE_AI_KEY` must also be set (it is the free brain for calls). Keep the secret out of chat and GitHub.

## 3. Incoming calls (Plivo console, Voice, Applications, XML)
- New application "Friday". Answer URL: `https://friday-tk9a.onrender.com/plivo/answer?k=YOUR_SECRET&mode=in` (POST).
- Hangup URL: `https://friday-tk9a.onrender.com/plivo/hangup?k=YOUR_SECRET` (POST).
- Phone Numbers: open your number, set Application Type XML and choose "Friday".

## 4. Forward your own number to it (from your phone's dialer)
- When busy or unanswered (usual choice): `**61*` + Plivo number + `#`, then call. (Some carriers use `**62*` for unreachable.)
- Off again: `##002#`.
Jio, Airtel and Vi differ a little; if one code fails, check the carrier's app for "call forwarding".

## 5. First real test (needs your yes at each step)
1. Tell Friday: "Reyaansh's number is ..." and say yes to save.
2. "Friday, call Reyaansh about ...". She reads the number back and waits for your yes.
3. Check the WhatsApp summary and `Documents\Friday Calls`.

## Limits built in
5 minutes per call, 10 calls a day, only numbers you saved and confirmed, never payments, codes or promises, always says she is an AI.

## Things I could not check without an account
- That Plivo's speech input uses the field name `Speech` and accepts `en-IN` and `hi-IN` as written.
- That Plivo sends the secret-carrying address back exactly as set (webhook signature checking is not used; the secret in the address is).
