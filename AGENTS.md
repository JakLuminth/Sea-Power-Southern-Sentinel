# Repository Guidelines

## Project Structure

Only `mod/` ships with Southern Sentinel ’85. Under `mod/campaigns/southern-sentinel-85/`, `campaign.ini` defines progression, adjacent INIs configure fleets and airbases, `missions/` holds scenarios and briefings, and `art/` contains XAML documents and PNGs.

Edit briefing text and layout directly in `missions/<mission stem>_briefing/BriefingText_en.xml`. If the title or dated summary changes, update `Name` or `Description` under `[Language_en]` in the matching mission INI. Titles combine the map code and `Name_en` from `campaign.ini`. Keep triggers, objectives, map labels and tactical messages in the INI.

## Local Development

Sea Power loads the XML and INIs directly. Run the offline checks from the repository root with Python 3.10 or later.

```powershell
python -m unittest discover -s scripts -p "test_*.py"
```

The tests in `scripts/` use only the standard library. Run them before submitting changes to catch broken mission references, inconsistent briefings and unavailable ships.

For playtesting, follow [README.md](README.md) to enable one copy under `StreamingAssets/southern-sentinel-85/` and start a new campaign.

## Style and Naming

Use four spaces and `snake_case` for Python functions. Match surrounding XML indentation and escape literal ampersands as `&amp;`. Use unindented `Key=Value` entries in INIs. Preserve key casing and the LF rules in `.gitattributes`. Run `git diff --check`.

Use map codes in player-facing text. Preserve legacy filenames and reserve tags. For example, map code `05B` uses `05 Hammer from Learmonth.ini` and `ss05`.

## Testing Guidelines

Name `unittest` files `scripts/test_*.py` and methods `test_*`. Cover victory, defeat and the effect of skipping optional missions. For roster changes, test the largest formations with shared hulls depleted. See [docs/validation.md](docs/validation.md) for installed catalog checks, terrain checks and playtests.

## Commits and Pull Requests

Use short, imperative subjects like `Add roster-backed dynamic forces to Southern Sentinel`. Keep related XML and INI edits together. In pull requests, identify affected missions, link related issues, and distinguish automated results from in-game observations. Attach screenshots for visual changes.
