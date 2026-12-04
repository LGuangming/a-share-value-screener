# Production task authorization (V11 add-on)

User-approved narrow local authorization, not a Bridge version upgrade. Existing BT03/BT04/BT05 and collection execution profiles are reused. The operations worker receives only owner-checked mkdir/ensure_directory/repair_directories permission in the exact BT05 V5 settlement directory; no repair is started by installation. Do not request repairs during an active run. No remote shell, sudoers, Docker group or socket access for Bridge. No new paid service.

The installer runs a trusted-path check, existing updater plan, verifies V11 and backtest profile/pipeline, requires no outstanding Bridge receipts before changing report aliases and the exact BT05 V5 operation allowlist and installs two fixed root-owned systemd tasks. It does not run apply or publish during installation. The timers remain disabled and stopped until the administrator explicitly enables them; retain the existing 1Panel deployment task as a manual fallback, not another schedule.

The installer and runtime require the two reviewed VPS scripts to match their SHA256 values. The release task runs the existing root-approved updater with its fixed confirmation, relying on its verified production receipt, image digest checks and rollback. GitHub [publish-production] is the release trigger. The technical task uses the installed worker only, first dry run then publish, checking coverage/date/counts and taking the existing production pipeline lock. The schedules defer when existing research/collection workers are active. No database migration or FIN24 change. The technical task has three evening attempts (20:30/21:30/22:30 Asia/Shanghai) plus a one-shot after a new Web revision.

Existing V11 requests (private queue):
- deployment_status report production-deploy-status
- task_logs report technical-screen-status (generic two-stage progress only, not candidate counts)
- run_pipeline bt05-v5-run; bt03-quality; previously approved research profiles.

Technical counts are retained locally in the root-written result receipt, not returned by V11's generic progress sanitizer. A failed dry run cannot publish. The actual VPS preflight, installation and real-market run remain required; no claim of live activation until returned evidence. Avoid manually starting production tasks concurrently. Do not enable a duplicate deployment scheduler.

Uninstall: disable and stop ashare-authorized-release.timer and ashare-authorized-technical.timer; wait for service completion before removing units; restore only these two report aliases and the previous BT05 V5 operation allowlist in both configs from the installer backup (preserve subsequent config changes), remove the 60-bt05-v5-repair.conf drop-in; systemctl daemon-reload. No image rollback is triggered by removal.
