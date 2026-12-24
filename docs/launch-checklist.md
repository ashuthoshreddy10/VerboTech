# Launch Checklist

For the invited trial, use [invited-pilot-plan.md](invited-pilot-plan.md) instead.

What the code cannot do for you. Work through it before taking real users.

## Must be done

- [ ] **Production AI provider.** NVIDIA's hosted API is offered for evaluation, not
      production ([terms](https://docs.api.nvidia.com/nim/docs/product)). Choose a paid
      service, set the `LLM_*` variables, and name the provider in `Privacy.jsx`.
- [ ] **Legal review** of `Privacy.jsx` and `Terms.jsx`. They are plain-language
      drafts, not legal advice. Voice and transcripts are personal data under
      India's DPDP Act and the GDPR.
- [ ] **Contact address.** Set `VITE_SUPPORT_EMAIL`.
- [ ] **Hosting** with HTTPS. Browsers block the microphone without it.
- [ ] **Settings.** `REQUIRE_CONSENT=true`, PostgreSQL, Redis, real
      `CORS_ALLOW_ORIGINS`, no `AUTH_DEV_BYPASS_TOKEN`.
- [ ] **Firebase.** Add the live domain, turn on email-enumeration protection, and
      check sign-up, reset and Google sign-in on the live site.
- [ ] **New reminder keys.** Run `python -m jobs.generate_vapid_keys` for the live
      server. Never reuse the pair in `tests/__init__.py`: it is public.
- [ ] **Backups.** They run daily by themselves. Copy the `backups` folder to a
      second place, and practise [a restore](deployment.md#backups) once.
- [ ] **Alerts.** Run `python -m jobs.setup_alerts`, optionally set `SENTRY_DSN`,
      and set `BACKEND_URL` for the [uptime check](deployment.md#monitoring).
- [ ] **Scheduled jobs.** Reminders, and `python -m jobs.purge_expired` daily. The
      Docker stack already runs both.

## Before claiming accuracy

Scores have not been checked against human coaches. Until they are, do not
publish an accuracy figure.

Collect at least 100 real answers, with written permission, across accents,
genders and microphones, 20 or more per group. Have two or more coaches rate each
one at `/benchmark` without seeing the AI score. [scoring.md](scoring.md) has the
commands. For ratings kept in a spreadsheet, `python -m jobs.evaluate_scores
ratings.csv` still works.

The report shows agreement with coaches and whether any group is scored unfairly.

## Not built

- Payments and plans.
- Under-18 users. DPDP needs verifiable parental consent, so the app is 18+ for
  now. This matters if you sell to schools.
- Several coordinators for one group, single sign-on, and college LMS links.
- A site in other languages. One exercise takes answers in them; everything else is
  English.
