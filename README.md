# cricket-autoclips

Self-running pipeline: after India matches it finds post-match interviews and press
conferences on BCCI.tv, cuts vertical 9:16 captioned clips with Gemini + ffmpeg, sends them
to Telegram (@D_autocricketclips_bot), and backs every clip + `metadata.json` up as a
workflow artifact (90 days) and a GitHub Release (newest 30 kept).

## On / off switch
Clip making only runs when the repo **variable** `CLIPS_ENABLED` is `true`
(Settings → Secrets and variables → Actions → Variables). It is `false` by default.

## Secrets needed (Settings → Secrets and variables → Actions → Secrets)
- `GEMINI_API_KEY`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

## Self-maintenance
- Latest ffmpeg / Python packages installed every run; Dependabot opens weekly update PRs.
- `keepalive.yml` commits monthly so GitHub never disables the schedule.
- Any failed run sends a Telegram alert.

## Manual run
Actions → autoclips → Run workflow (optionally paste a BCCI.tv video URL). Still needs `CLIPS_ENABLED=true`.
