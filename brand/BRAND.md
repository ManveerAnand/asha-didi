# ASHA Didi identity

**Visit boliye. Hisaab rakhiye.**  
**Speak the visit. Keep your record.**

ASHA Didi is a voice register for household visits and incentive claims. The open doorway places the mark at the end of a home visit. Three solid bars capture the voice entry. The doorway carries the identity across the home screen, printed handoffs, and the ANM view. The lockup uses the name from Round 1. [Mark studies](explorations/directions.svg) · [Name recommendation](NAME.md)

## Logo

| Use | Asset |
| --- | --- |
| White, paper, or marigold background | [Ink mark](logo-mark.svg) or [horizontal wordmark](logo-wordmark.svg) |
| Ink or another solid dark background | [White mark](logo-mark-white.svg) |
| Black-ink print or grayscale documents | [Mono mark](logo-mark-mono.svg) |
| App header, launcher, browser tab, and splash | The app's pearl orb on ink, exported by `brand/render_icons.py` into `brand/icons/`, `web/public/icons/` and the Android resources. The doorway mark stays on printed and repository artwork. |

- **Clear space** · Leave one doorway stroke width of open space on every side of the visible artwork, about 11% of the 64-unit mark canvas. The lockup includes this separation between the mark and lettering.
- **Minimum sizes** · Use the standalone mark from 16 × 16 CSS pixels or 6 mm in print. Set the horizontal wordmark at 112 CSS pixels wide or 28 mm in print. The app header icon is 36 × 36 CSS pixels. The maskable and adaptive icons keep the whole orb inside the platform’s safe circle.
- **Do** preserve the silhouette, proportions, and breathing room. Give the tile a flat ink field and make the brand link’s text the accessible name.
- **Avoid** outlining, stretching, rotating, introducing shadows into the mark, or adding lettering to the launcher artwork. Keep the mark off detailed photography and patterned UI controls.

## Palette

The app’s existing tokens carry through the identity.

| Name | Token and hex | Use |
| --- | --- | --- |
| Ink | `--ink` · `#1B2559` | Text, main brand surfaces, launcher tile |
| Marigold | `--gold` · `#E8920C` | Voice action and mark on ink |
| Paper | `--paper` · `#F2F4F8` | App background |
| Danger | `--danger` · `#C62E2E` | Danger signs paired with words and an icon |
| OK | `--ok` · `#1F7A4D` | Explicitly confirmed or approved states |

Use ink type on paper, white, and marigold. White type works on ink. Keep low-contrast marigold accents on paper decorative and pair red or green with a plain-language label. Reserve danger red for referral-related urgency and green for completed steps. Pale containers already used by the app include marigold `#FDF0DA`, danger `#FCE6E6`, and OK `#E1F3E9`.

## Type

- **Baloo 2** at 700–800 for headings, the amount in the ledger, and primary action text. The SVG wordmark outlines the actual Baloo 2 letterforms.
- **Hind** at 400–600 for instructions, visit details, and captions. Use 700 for compact status labels and important short instructions.
- Keep the app’s 18 px base for UI reading. Allow wrapping and Hindi vowel marks room above and below the baseline. Use the existing Noto Sans Devanagari and system fallbacks if the web fonts are unavailable.

## Voice and tone

Address the worker with respect. Use short, familiar verbs, one action at a time, and everyday Roman Hinglish on screen. Keep the spoken Hindi in Devanagari with numbers written out. When a number could be misheard, pair word and digit on screen.

| Moment | Use | Avoid |
| --- | --- | --- |
| Start a visit | “Visit boliye.” | “Start capturing patient data.” |
| Read back | “Sunita Devi, saat (7) mahine pregnant. Sahi hai?” | “We’ve saved your diagnosis.” |
| Ask for a correction | “Mahina dobara boliye.” | “Invalid input.” |
| Confirm an entry | “Visit darj ho gayi.” | “Shabash, didi!” |
| Explain claim status | “Yeh claim ANM ki manzoori ka intezaar kar raha hai.” | “Paise mil gaye!” |

## SAMPLE and safety labels

- Put **SAMPLE rate** next to every sample rate and every total calculated from sample rates. Keep it visible in the same card, receipt, print view, and screenshot. For spoken totals, say “Yeh sample dar ke hisaab se hai.” Label demo rows that use invented data with **SAMPLE visit** when presenting them as examples.
- Lead with **Danger sign** and the exact referral action returned by the fixed rule. Example “Danger sign. Sunita Devi ko aaj PHC refer kijiye.” Use an alert icon with the label and keep the action in text for someone who cannot hear the read-back.
- Use the rule’s level of urgency. For a danger alert, avoid diagnosis language, medication instructions, and promises about outcomes. In demo and pilot materials, say “Danger-sign rules need review by health officials before field use.”

## Exporting

The [brand sheet](brand-sheet.html) is self-contained. To rebuild icons and PNG artwork from the repository root, use Python 3 with Pillow and Playwright. The script uses installed Chrome, or Playwright Chromium if Chrome is unavailable.

```powershell
python -m venv brand/.venv
brand/.venv/Scripts/python.exe -m pip install Pillow playwright
brand/.venv/Scripts/python.exe brand/render_assets.py
```

If needed, install the fallback browser with `brand/.venv/Scripts/python.exe -m playwright install chromium`. The capture of the running home screen is a separate verification image. The brand sheet embeds Baloo 2 and Hind under the SIL Open Font License, included in the file.
