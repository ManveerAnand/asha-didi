"""Pregnancy month and child age that move with the calendar.

A pregnancy month is stated on one day (households.pregnancy_noted_on); every day since adds to it.
A child's age always comes from child_dob. Mirrored for the offline app in web/src/nlu/age.ts.
"""
from datetime import date

from app.nlu.numbers import number_words_hi

CAP_DAYS = 9 * 30 + 15  # nobody is "9 mahine 20 din" on paper; stop here and say she may be due
DUE_DAYS = 9 * 30
CONTRADICTS_MONTHS = 2  # a spoken month this far from the projection is asked about once
CONTRADICTS_DAYS = 10   # same for a child's age in days


def _day(value, fallback):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return fallback


def pregnancy_projection(household, today=None):
    """(months, days, elapsed_days, due_possible) or None when she has no pregnancy month on record."""
    today = today or date.today()
    month = household.get("pregnancy_month")
    if month is None:
        return None
    elapsed = max((today - _day(household.get("pregnancy_noted_on"), today)).days, 0)
    total = month * 30 + (household.get("pregnancy_noted_days") or 0) + elapsed
    months, days = divmod(min(total, CAP_DAYS), 30)
    return months, days, elapsed, total > DUE_DAYS


def register_month(household, today=None):
    """The month to prefill when she does not say one: the projection, not the number last typed in."""
    projection = pregnancy_projection(household, today)
    return projection[0] if projection else household.get("pregnancy_month")


def child_days(household, today=None):
    dob = household.get("child_dob")
    if not dob:
        return None
    return max(((today or date.today()) - _day(dob, date.today())).days, 0)


def child_label(days):
    """Digits for the screen: under 60 days in days, then months, then years."""
    if days < 60:
        return f"{days} din", f"{number_words_hi(days)} दिन"
    years, months = divmod(round(days * 12 / 365), 12)
    text = [f"{years} saal"] if years else []
    speech = [f"{number_words_hi(years)} साल"] if years else []
    if months or not years:
        text.append(f"{months} mahine")
        speech.append(f"{number_words_hi(months)} महीने")
    return " ".join(text), " ".join(speech)


def pregnancy_label(months, days):
    text, speech = f"{months} mahine", f"{number_words_hi(months)} महीने"
    if days:
        text, speech = f"{text} {days} din", f"{speech} {number_words_hi(days)} दिन"
    return text, speech


def age_estimate(household, today=None):
    """The household API's `age_estimate`, or None for a house with neither a pregnancy nor a child."""
    today = today or date.today()
    projection = pregnancy_projection(household, today)
    if projection:
        months, days, elapsed, due = projection
        estimated = elapsed > 0
        text, speech = pregnancy_label(months, days)
        said = household["pregnancy_month"]
        if estimated:
            text, speech = f"lagbhag {text}", f"लगभग {speech}"
        if due:
            text, speech = f"{text}, due ho sakti hai", f"{speech}, डिलीवरी हो सकती है"
        return {
            "kind": "pregnancy", "text": text, "speech": speech, "estimated": estimated,
            "last_said_text": f"Pichhli baar ({elapsed} din pehle) {said} mahine bataya tha" if estimated else None,
            "months": months, "days": days,
        }
    days = child_days(household, today)
    if days is None:
        return None
    text, speech = child_label(days)
    return {
        "kind": "child", "text": text, "speech": speech, "estimated": False, "last_said_text": None,
        "months": None if days < 60 else round(days * 12 / 365), "days": days,
    }


CHECK = "check:"  # a missing-list entry: "check:pregnancy_month:<months>:<days>:<said>" or "check:child_age_days:<days>:<said>"


def contradiction(household, key, value, today=None):
    """The CHECK entry to ask about when `value` is far from what the register projects, else None."""
    today = today or date.today()
    if key == "pregnancy_month":
        projection = pregnancy_projection(household, today)
        if not projection or projection[2] == 0:
            return None  # stated today: nothing to project
        months, days, _, _ = projection
        if abs(value - (months + days / 30)) < CONTRADICTS_MONTHS:
            return None
        return f"{CHECK}{key}:{months}:{days}:{value}"
    expected = child_days(household, today)
    if expected is None or abs(value - expected) <= CONTRADICTS_DAYS:
        return None
    return f"{CHECK}{key}:{expected}:{value}"


def check_question(entry):
    """"Pichhli baar ke hisaab se ab lagbhag X hona chahiye. Y sahi hai?" for a CHECK entry."""
    _, key, *numbers = entry.split(":")
    if key == "pregnancy_month":
        months, days, said = map(int, numbers)
        (x, x_hi), (y, y_hi) = pregnancy_label(months, days), pregnancy_label(said, 0)
        source, source_hi = "Pichhli baar", "पिछली बार"
    else:
        expected, said = map(int, numbers)
        (x, x_hi), (y, y_hi) = child_label(expected), child_label(said)
        source, source_hi = "Register", "रजिस्टर"
    return {
        "text": f"{source} ke hisaab se ab lagbhag {x} hona chahiye. {y} sahi hai?",
        "speech": f"{source_hi} के हिसाब से अब लगभग {x_hi} होना चाहिए। {y_hi} सही है?",
    }
