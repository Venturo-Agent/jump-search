# Acme team runbook (fictional example)

## Deploy

Production deploys go only through `make release`; never push straight to main.

## Mail

Customer emails are sent with `mailer send --template receipt`; always preview first.

## Cleanup

Never use `rm -rf`; move files to the trash with `gio trash` instead.

## 重開服務

重開機器人只用 `scripts/restart.sh`，禁止直接 kill 程序。
