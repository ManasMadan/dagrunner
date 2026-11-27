---
name: add-env-var
description: Add, rename or remove a setting read from the environment. Use when code needs a new setting, a secret or a switch.
argument-hint: <NAME>
---

# Add a setting

A setting lives in five places, and all of them change together.

1. **`core/config/settings.py`**: a field on `Settings` (or on a manager's own
   settings class), lower-case, with its type, its default and a constraint (`gt=0` for a
   duration). A duration ends in `_s`. A setting with no sensible default has none, so a
   missing value fails at startup.
2. **`.env.example`**: one line `NAME=default`, upper-case, with a one-line comment above
   it saying what it does. A secret gets an empty value. `make doctor` then reports the
   key as missing from existing `.env` files until each person adds it.
3. **`docker-compose.yml`**: if a container needs a different value than the default
   (a host name inside the Compose network, a worker's `POOL`), set it in that
   service's `environment`.
4. **`README.md`**: the configuration table gets a row (name, default, what it does).
5. **Tests**: `core/config/tests/test_settings.py` checks every field is in
   `.env.example` (`test_every_setting_is_documented`); a manager's settings class goes
   in its `ALL_SETTINGS` tuple. Add a test for the setting's effect where it is used,
   passing the value through the constructor rather than the environment.

Only an app (`apps/<process>/main.py`) reads `Settings`; everything else gets the value
through its constructor.

Removing one: delete it from all five places in one change. Renaming one is a removal and
an addition.

## Done when

The verify skill passes, and `make doctor` in a checkout with an updated `.env` reports
`.env: ok`.
