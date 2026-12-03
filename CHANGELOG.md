# Changelog

## 1.2.0 (2026-12-02)

### Added
- Windows setup and update scripts that run the bot as a scheduled task.
- A scheduled sync missed while the machine was off or asleep now runs once it is back.
- Log file (`bot.log`) when running without a console window.

### Changed
- Example settings and defaults use generic staff role names.

## 1.1.0 (2026-12-02)

### Added
- `/contracts` switches to a new season's sheet after checking it, then posts a preview.
- `/unlinked` lists members who aren't in the MMS tab.
- `/clearmanual` removes manual tiers from spectators who aren't contracted.
- `NoSync` role: members holding it are never changed.
- Manual tiers: a non-contracted member with Spectator and a tier role is left alone.
- Support for several staff roles.

### Changed
- "Contracted" now requires an MMR and a tier, with a status that isn't ignored (Perm FA in Waiting, Former, Dropped).
- `/mmr` shows effective MMR, base MMR and status instead of the RSC ID.
- Sync reports use mentions without pinging and no longer show Discord IDs.

### Removed
- The exclusion list, `/exclude` commands and backup file, replaced by manual tiers and `NoSync`.

## 1.0.0 (2026-12-02)

### Added
- Daily and on-demand tier role sync from the MMS and Contracts tabs.
- Spectator role for members without a contract.
- `/mmr` lookup, `/sync` with dry run, and sync reports.
- Safety guard against mass demotions.
- Exclusion list with `/exclude` commands.
- Unit tests and Linux deployment scripts.
