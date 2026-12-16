# A watch on the monitoring itself

**Status: built (2026-12-16).** `scripts/watch-host.sh` is tested, but its cron job isn't set up yet, and the emails need a mail server in `.env` ([how](runbook.md#the-host-watch)).

## The gap

Alert emails come from Grafana, which runs in Docker next to AURORA ([runbook](runbook.md#alert-emails)). When Docker, Prometheus or Grafana stops, nothing is left to send the email, so the alert that matters most never arrives.

## The plan: a cron job on the host

A cron job runs outside Docker, so it still runs when Docker or the monitoring has stopped. Every 5 minutes it runs `scripts/watch-host.sh`, which:

1. **Checks** that:
   - Docker answers (`docker version`, which asks the Docker service too);
   - Prometheus is ready (`http://127.0.0.1:9090/-/ready`);
   - Grafana is healthy (`http://127.0.0.1:3000/api/health`).

   Each check has a time limit of 10 s. AURORA's own services are not checked here: Prometheus already alerts about them (`AuroraTargetDown` and the others), as long as Prometheus and Grafana run.
2. **Sends one email when a check fails** twice in a row, so a restart during `make up` isn't reported. It sends one more when everything works again. A state file in the git-ignored `artifacts/host-watch` remembers what was sent, so a long outage gives two emails, not one every 5 minutes. If something else fails during an outage, that gives an email of its own. An email that couldn't be sent is tried again at the next run.
3. **Sends with the alert mail settings in `.env`** (`ALERT_EMAIL_TO`, `ALERT_EMAIL_FROM`, `ALERT_SMTP_HOST`, `ALERT_SMTP_USER`, `ALERT_SMTP_PASSWORD`), using the Mac's own `curl`, which speaks SMTP with STARTTLS. The password goes to `curl` through its standard input, never on the command line, where other processes could see it. Without `ALERT_EMAIL_TO` the script only logs.
4. **Logs** each run's result in one line to `artifacts/host-watch/watch.log`, which it keeps short.

## What it does not catch

- **The Mac being off, asleep or without network.** Then cron doesn't run either. Only something on another machine can notice that, such as a heartbeat service that emails when AURORA stops calling in. That stays an open item in the [todo](../todo.md).
- **A mail server that refuses the email.** The log says so, but nobody is told.

## Things to know on macOS

- **Cron and the `Documents` folder.** macOS protects `Documents`, and cron can't read a script there until `/usr/sbin/cron` gets Full Disk Access in System Settings → Privacy & Security. That gives cron access to every protected folder. Keeping the project outside `Documents` avoids it.
- **Cron's limited `PATH`.** It doesn't include Homebrew's `docker`, so the script sets its own `PATH`.
- **Installing.** The project owner adds the job (`crontab -e`, one line that the runbook gives), because it changes the Mac's configuration. `make watch-host` runs the same script once by hand.

## Checks

- Tests (`tests/unit/test_watch_host.py`) run the script with stand-ins for Docker, Prometheus and Grafana. It sends with the real `curl` to a local mail server that demands encryption and a login:
  - every check failing and recovering;
  - one failure not reported, two reported once;
  - the recovery email;
  - no email without `ALERT_EMAIL_TO`;
  - nothing sent without encryption, and the email tried again later;
  - the password not on any command line or in any file;
  - Docker hanging instead of failing.
- **Run on this Mac (2026-12-16)** with the environment cron gives a script: all three checks answered.
- **Still to do by hand, once installed:** `docker compose stop grafana` gives an email within about 10 minutes, and `docker compose start grafana` gives the all-clear.
