import json
from calendar import monthrange
from datetime import date, timedelta

from app.claims import hbnc_days, on_visit
from app.danger import evaluate
from app.db import connect


def _renamed(households, swap):
    """Another ASHA's register: same shape, her own people. Names the tour and examples speak stay as they are."""
    out = []
    for name, name_hi, aliases, *rest in households:
        first, first_hi = name.split()[0], name_hi.split()[0]
        if first in swap:
            new, new_hi = swap[first]
            name, name_hi = name.replace(first, new, 1), name_hi.replace(first_hi, new_hi, 1)
            aliases = [new if a == first else new_hi if a == first_hi else a for a in aliases]
        out.append((name, name_hi, aliases, *rest))
    return out


def seed_if_empty(profile=None):
    """profile (workspace.PROFILES): another ASHA of the same sector, with her own name, village and households."""
    profile = profile or {}
    swap = profile.get("names", {})
    today = date.today()
    birth_year, month_index = divmod(today.year * 12 + today.month - 5, 12)
    birth_month = month_index + 1
    four_months_ago = date(birth_year, birth_month, min(today.day, monthrange(birth_year, birth_month)[1]))
    with connect(write=True) as db:
        # Databases seeded before the ASHA was renamed
        db.execute("UPDATE asha SET name = 'Sunita Devi' WHERE name = 'Meena Devi'")
        if db.execute("SELECT 1 FROM households LIMIT 1").fetchone():
            return
        db.execute(
            "INSERT OR IGNORE INTO asha VALUES (1, ?, ?, ?, ?, ?, ?)",
            (profile.get("asha", "Sunita Devi"), profile.get("village", "Bakraur"), "Bodh Gaya", "Gaya", "Bihar", "Sushila Kumari"),
        )
        # Ages are elapsed days. The HBNC schedule counts the day of birth as day one.
        households = [
            ("Sunita Devi", "सुनीता देवी", ["Sunita", "सुनीता", "Ramesh ki patni", "रमेश की पत्नी"], "pregnant", 7, None, False),
            ("Sunita Kumari", "सुनीता कुमारी", ["Sunita", "सुनीता", "Suresh ki patni", "सुरेश की पत्नी"], "eligible_couple", None, None, False),
            ("Rekha Kumari", "रेखा कुमारी", ["Rekha", "रेखा", "Raju ki patni", "राजू की पत्नी"], "newborn", None, 2, False),
            ("Pooja Devi", "पूजा देवी", ["Pooja", "पूजा", "Ajay ki patni", "अजय की पत्नी"], "eligible_couple", None, None, False),
            ("Anjali", "अंजलि", ["Anjali", "अंजलि", "Suman ki beti", "सुमन की बेटी"], "child", None, 280, True),
            ("Lalita Devi", "ललिता देवी", ["Lalita", "ललिता", "Vijay ki patni", "विजय की पत्नी"], "pregnant", 4, None, False),
            ("Neelam Devi", "नीलम देवी", ["Neelam", "नीलम", "Deepak ki patni", "दीपक की पत्नी"], "pregnant", 5, None, False),
            ("Kavita Kumari", "कविता कुमारी", ["Kavita", "कविता", "Manoj ki patni", "मनोज की पत्नी"], "pregnant", 8, None, False),
            ("Rekha Devi", "रेखा देवी", ["Rekha", "रेखा", "Mukesh ki patni", "मुकेश की पत्नी"], "pregnant", 6, None, False),
            ("Mamta Devi", "ममता देवी", ["Mamta", "ममता", "Sanjay ki patni", "संजय की पत्नी"], "pregnant", 3, None, False),
            ("Rani Kumari", "रानी कुमारी", ["Rani", "रानी", "Anil ki patni", "अनिल की पत्नी"], "newborn", None, 18, False),
            ("Seema Devi", "सीमा देवी", ["Seema", "सीमा", "Vinod ki patni", "विनोद की पत्नी"], "newborn", None, 24, False),
            ("Geeta Devi", "गीता देवी", ["Geeta", "गीता", "Amit ki patni", "अमित की पत्नी"], "newborn", None, 32, False),
            ("Ritu Kumari", "ऋतु कुमारी", ["Ritu", "ऋतु", "Ravi ki patni", "रवि की पत्नी"], "newborn", None, 36, False),
            ("Rahul", "राहुल", ["Rahul", "राहुल", "Nisha ka beta", "निशा का बेटा"], "child", None, 330, False),
            ("Khushi", "खुशी", ["Khushi", "खुशी", "Sita ki beti", "सीता की बेटी"], "child", None, 405, True),
            ("Sunita Devi", "सुनीता देवी", ["Sunita", "सुनीता", "Mahesh ki patni", "महेश की पत्नी"], "child", None, (today - four_months_ago).days, False),
            ("Sangeeta Devi", "संगीता देवी", ["Sangeeta", "संगीता", "Arun ki patni", "अरुण की पत्नी"], "eligible_couple", None, None, False),
            ("Manju Devi", "मंजू देवी", ["Manju", "मंजू", "Pawan ki patni", "पवन की पत्नी"], "eligible_couple", None, None, False),
            ("Renu Kumari", "रेणु कुमारी", ["Renu", "रेणु", "Alok ki patni", "आलोक की पत्नी"], "eligible_couple", None, None, False),
        ]
        households = _renamed(households, swap)
        register = [
            ("Ramesh", None, "Purab tola", "Peepal ke paas", 25),
            ("Suresh", None, "Mandir tola", "Mandir ke paas", 27),
            ("Raju", None, "Uttar tola", "School ke paas", 23),
            ("Ajay", None, "Dakshin tola", "Panchayat ghar ke paas", 26),
            (None, "Bimal", "Mandir tola", "Kuen ke paas", 0),
            ("Vijay", None, "Paschim tola", "Anganwadi ke paas", 24),
            ("Deepak", None, "Purab tola", "Dukaan ke paas", 28),
            ("Manoj", None, "Dakshin tola", "Pokhar ke paas", 22),
            ("Mukesh", None, "Paschim tola", "School ke pichhe", 27),
            ("Sanjay", None, "Uttar tola", "Chaupal ke paas", 26),
            ("Anil", None, "Mandir tola", "Dak ghar ke paas", 29),
            ("Vinod", None, "Paschim tola", "Aam ke ped ke paas", 24),
            ("Amit", None, "Purab tola", "Paani tanki ke paas", 28),
            ("Ravi", None, "Uttar tola", "Nahar ke paas", 22),
            (None, "Prakash", "Dakshin tola", "Hanuman mandir ke paas", 0),
            (None, "Santosh", "Purab tola", "Pul ke paas", 1),
            ("Mahesh", None, "Paschim tola", "Hand pump ke paas", 24),
            ("Arun", None, "Uttar tola", "Baragad ke paas", 32),
            ("Pawan", None, "Dakshin tola", "Chakki ke paas", 30),
            ("Alok", None, "Mandir tola", "Chowk ke paas", 23),
        ]
        for household_id, (household, card) in enumerate(zip(households, register, strict=True), start=1):
            name, name_hi, aliases, category, month, child_age, vaccine_due = household
            dob = today - timedelta(days=child_age) if child_age is not None else None
            vaccine_date = {5: today, 16: today - timedelta(days=1)}.get(household_id)
            db.execute(
                """
                INSERT INTO households (id, name, name_hi, aliases, category, pregnancy_month, child_dob,
                                        phone_last4, vaccine_due, husband_name, father_name, tola, landmark, age,
                                        vaccine_due_date, delivery_type, pregnancy_noted_on)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    household_id, name, name_hi, json.dumps(aliases, ensure_ascii=False),
                    category, month, dob.isoformat() if dob else None,
                    str(4100 + household_id), vaccine_due, *card, vaccine_date.isoformat() if vaccine_date else None,
                    "institutional" if category == "newborn" else None, None,
                ),
            )

        def add_visit(visit_type, household_id, recorded_date, services, symptoms=(), transcript="", approve=False, readings=None):
            _, _, _, _, month, age, _ = households[household_id - 1]
            child_age = max(0, age - (today - recorded_date).days) if age is not None else None
            recorded_at = f"{recorded_date.isoformat()}T00:00:00"
            visit_id = db.execute(
                """
                INSERT INTO visits (household_id, visit_type, pregnancy_month, child_age_days,
                                    services_given, referral_made, visit_date, symptoms, transcript, readings)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    household_id, visit_type, month, child_age, json.dumps(services),
                    "referral_slip" in services, recorded_date.isoformat(), json.dumps(list(symptoms)), transcript,
                    json.dumps(readings or {}),
                ),
            ).lastrowid
            if visit_type == "ANC":  # her month was said at her latest visit
                db.execute("UPDATE households SET pregnancy_noted_on = MAX(COALESCE(pregnancy_noted_on, ''), ?) WHERE id = ?",
                           (recorded_date.isoformat(), household_id))
            visit = {
                "id": visit_id, "household_id": household_id, "visit_type": visit_type,
                "visit_date": recorded_date.isoformat(), "child_age_days": child_age, "other": [],
                "services_given": list(services), "referral_made": "referral_slip" in services, "transcript": transcript,
            }
            household_row = db.execute("SELECT * FROM households WHERE id = ?", (household_id,)).fetchone()
            line_ids = on_visit(db, visit, household_row, recorded_at)
            if symptoms:
                name, name_hi = households[household_id - 1][:2]
                alerts = evaluate(
                    {"visit_type": visit_type, "symptoms": list(symptoms)},
                    {"id": household_id, "name": name, "name_hi": name_hi},
                )
                db.executemany(
                    """
                    INSERT INTO alerts (visit_id, household_id, rule_id, text, speech, created_at)
                    VALUES (:visit_id, :household_id, :rule_id, :text, :speech, :created_at)
                    """,
                    [{**alert, "visit_id": visit_id, "created_at": recorded_at} for alert in alerts],
                )
            if approve:
                db.executemany(
                    "UPDATE claim_lines SET status = 'approved' WHERE id = ? AND status = 'awaiting_anm'",
                    [(line_id,) for line_id in line_ids],
                )

        # Newborns get their HBNC visits on the scheduled days; Ritu's day-28 visit was missed.
        for household_id in (11, 12, 13, 14):
            life_day = households[household_id - 1][5] + 1
            for scheduled in hbnc_days("institutional"):
                if scheduled < life_day and not (household_id == 14 and scheduled == 28):
                    # "vajan liya" needs the number too, or the recap mentions a weight the card cannot show
                    weight = round(2.7 + 0.02 * household_id + 0.025 * scheduled, 2)
                    add_visit("HBNC", household_id, today - timedelta(days=life_day - scheduled), ("weight_check",),
                              readings={"weight_kg": weight})

        groups = [
            ("ANC", (7, 8, 9, 10), profile.get("anc", 20), ("bp_check", "ifa_tablets")),
            ("IMMUNISATION", (15, 16, 17), 6, ("vaccine_given",)),
            ("FP_REFERRAL", (18,), 1, ("fp_service_done",)),
            ("FP_REFERRAL", (4, 19), 2, ("fp_counselling", "referral_slip")),
        ]
        for visit_type, household_ids, count, services in groups:
            for index in range(count):
                danger_seed = visit_type == "ANC" and index == count - 1
                days_ago = 1 if danger_seed else index + 1
                household_id = household_ids[index % len(household_ids)]
                transcript = ""
                if visit_type == "FP_REFERRAL" and "referral_slip" in services:
                    transcript = {
                        4: "Pooja Devi ko Copper-T ke liye referral diya",
                        19: "Manju Devi ko Antara injection ke liye referral diya",
                    }[household_id]
                    for old, (new, _) in swap.items():
                        transcript = transcript.replace(old, new)
                add_visit(
                    visit_type, household_id, max(today.replace(day=1), today - timedelta(days=days_ago)), services,
                    ["high_bp", "swelling"] if danger_seed else (), transcript, approve=(index + profile.get("offset", 0)) % 2 == 0,
                )
        db.execute("UPDATE households SET pregnancy_noted_on = ? WHERE pregnancy_month IS NOT NULL AND pregnancy_noted_on IS NULL",
                   (today.isoformat(),))  # no visit yet: her month is as of today
        if "pending" in profile:  # each ASHA leaves a different amount waiting on the supervisor
            waiting = [row[0] for row in db.execute("SELECT id FROM claim_lines WHERE status = 'awaiting_anm' ORDER BY id")]
            db.executemany("UPDATE claim_lines SET status = 'approved' WHERE id = ?",
                           [(line_id,) for line_id in waiting[:max(0, len(waiting) - profile["pending"])]])
