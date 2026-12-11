# j97-bot
name: J97 watcher

on:
  schedule:
    - cron: "*/5 * * * *"   # every 5 minutes (GitHub may delay a few minutes)
  workflow_dispatch:         # lets you press "Run workflow" to test

permissions:
  contents: write            # needed to save seen.json back to the repo

concurrency:
  group: j97-watcher
  cancel-in-progress: false

jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Check eBay for new J97s
        env:
          EBAY_CLIENT_ID: ${{ secrets.EBAY_CLIENT_ID }}
          EBAY_CLIENT_SECRET: ${{ secrets.EBAY_CLIENT_SECRET }}
          NTFY_TOPIC: ${{ secrets.NTFY_TOPIC }}
        run: python j97_bot.py

      - name: Save seen listings
        run: |
          git config user.name "j97-bot"
          git config user.email "j97-bot@users.noreply.github.com"
          git add seen.json
          git diff --cached --quiet || git commit -m "update seen listings"
          git push
