# Testing

## Automatic

| What | Command | Time |
|---|---|---|
| Backend, SQLite | `./run_tests.sh` | 30 s |
| Backend, PostgreSQL | `DATABASE_URL=postgresql+psycopg://... python -m unittest discover -s tests -t .` in `confidence-backend`, on an empty database | 3 min |
| Website | `npm test` in `confidence-speaker` | 10 s |
| Recording in a browser | `npm run test:browser` | 50 s |
| Style and build | `npm run lint && npm run build` | 20 s |
| Real AI | `python -m evals.run_live`. Uses the key and quota in `.env` | 45 s |

All but the last run on every pull request.

**What the browser tests are.** Real Chrome and the real website, with Chrome's
pretend microphone and camera and a **simulated server**. They cover refused and
missing microphones, dropped and refused connections, repeated finishing, late and
missing scores, partial reports, lost access, phone width and both themes. They do
not prove that a real microphone, phone or network works.

Never run tests against a database you want to keep. The test runner makes its own.

## Checks that need a person

Do these once before the trial and again after changing the recorder. Write down the
device and browser.

- [ ] Laptop microphone, Chrome: record a minute. The words in the report are right.
- [ ] The same with a wired and a Bluetooth headset.
- [ ] Android phone, Chrome. Then with the screen locked halfway.
- [ ] iPhone, Safari. This has never been tried.
- [ ] Firefox. This has never been tried.
- [ ] Unplug the microphone during a recording. The page says so.
- [ ] Turn Wi-Fi off for five seconds during a recording. The whole answer is scored.
- [ ] Move a phone from Wi-Fi to mobile data during a recording.
- [ ] Camera practice: the picture shows, and the camera light goes off afterwards.
- [ ] Refuse the microphone, then allow it. The page explains how.
- [ ] Sign up with a new address, confirm it, and reset a password.
- [ ] Take a phone call during a recording.
