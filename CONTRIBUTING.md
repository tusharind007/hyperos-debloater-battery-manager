# Contributing

Contributions are welcome — especially **tested package reports** from different Xiaomi, POCO, and Redmi devices across HyperOS 1–4 / MIUI!

## Adding or Updating Packages (`packages_db.json`)
Before opening a PR:
1. Confirm the package is **not** part of shared `uid:1000` (check with `adb shell pm list packages -U --user 0 | grep <pkg>`).
2. Confirm it is **not** required for booting, Settings, notifications, calls, or Play Services.
3. Include your **device model, codename, and HyperOS/Android version** in the PR description.
4. Run the test suite:
   ```bash
   python -m unittest discover -s tests -v
   ```
   Tests automatically verify there are no duplicate IDs, invalid tiers, or collisions with `protected_prefixes`.

## Reporting Bugs
Use the **Bug Report** issue template and include your device info & anonymized log output (feel free to redact your serial number).

## Code Guidelines
- Keep runtime dependencies **zero** (Python 3.10+ standard library only).
- Ensure every new ADB mutating command handles disconnects cleanly and is **idempotent**.
- Never target Work Profiles (`User 10`+) unless explicitly opt-in.
