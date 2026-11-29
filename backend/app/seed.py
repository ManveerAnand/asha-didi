import json
from datetime import date, timedelta

from app.claims import create_claim
from app.db import connect


def seed_if_empty():
    today = date.today()
    with connect(write=True) as db:
        if db.execute("SELECT 1 FROM asha LIMIT 1").fetchone():
            return
        db.execute(
            "INSERT INTO asha VALUES (1, ?, ?, ?, ?, ?, ?)",
            ("Meena Devi", "Bakraur", "Bodh Gaya", "Gaya", "Bihar", "Sushila Kumari"),
        )
        # Ages are elapsed days. The HBNC schedule counts the day of birth as day one.
        households = [
            ("Sunita Devi", "सुनीता देवी", ["Sunita", "सुनीता", "Ramesh ki patni", "रमेश की पत्नी"], "pregnant", 7, None, False),
            ("Sunita Kumari", "सुनीता कुमारी", ["Sunita", "सुनीता", "Mohan ki patni", "मोहन की पत्नी"], "eligible_couple", None, None, False),
            ("Rekha Kumari", "रेखा कुमारी", ["Rekha", "रेखा", "Raju ki patni", "राजू की पत्नी"], "newborn", None, 2, False),
            ("Pooja Devi", "पूजा देवी", ["Pooja", "पूजा", "Ajay ki patni", "अजय की पत्नी"], "eligible_couple", None, None, False),
            ("Anjali", "अंजलि", ["Anjali", "अंजलि", "Suman ki beti", "सुमन की बेटी"], "child", None, 280, True),
            ("Lalita Devi", "ललिता देवी", ["Lalita", "ललिता", "Vijay ki patni", "विजय की पत्नी"], "pregnant", 4, None, False),
            ("Neelam Devi", "नीलम देवी", ["Neelam", "नीलम", "Deepak ki patni", "दीपक की पत्नी"], "pregnant", 5, None, False),
            ("Kavita Kumari", "कविता कुमारी", ["Kavita", "कविता", "Manoj ki patni", "मनोज की पत्नी"], "pregnant", 8, None, False),
            ("Usha Devi", "उषा देवी", ["Usha", "उषा", "Mukesh ki patni", "मुकेश की पत्नी"], "pregnant", 6, None, False),
            ("Mamta Devi", "ममता देवी", ["Mamta", "ममता", "Sanjay ki patni", "संजय की पत्नी"], "pregnant", 3, None, False),
            ("Rani Kumari", "रानी कुमारी", ["Rani", "रानी", "Anil ki patni", "अनिल की पत्नी"], "newborn", None, 18, False),
            ("Seema Devi", "सीमा देवी", ["Seema", "सीमा", "Vinod ki patni", "विनोद की पत्नी"], "newborn", None, 24, False),
            ("Geeta Devi", "गीता देवी", ["Geeta", "गीता", "Amit ki patni", "अमित की पत्नी"], "newborn", None, 32, False),
            ("Ritu Kumari", "ऋतु कुमारी", ["Ritu", "ऋतु", "Ravi ki patni", "रवि की पत्नी"], "newborn", None, 36, False),
            ("Rahul", "राहुल", ["Rahul", "राहुल", "Nisha ka beta", "निशा का बेटा"], "child", None, 330, False),
            ("Khushi", "खुशी", ["Khushi", "खुशी", "Sita ki beti", "सीता की बेटी"], "child", None, 405, False),
            ("Aman", "अमन", ["Aman", "अमन", "Kiran ka beta", "किरण का बेटा"], "child", None, 510, False),
            ("Sangeeta Devi", "संगीता देवी", ["Sangeeta", "संगीता", "Arun ki patni", "अरुण की पत्नी"], "eligible_couple", None, None, False),
            ("Manju Devi", "मंजू देवी", ["Manju", "मंजू", "Pawan ki patni", "पवन की पत्नी"], "eligible_couple", None, None, False),
            ("Renu Kumari", "रेणु कुमारी", ["Renu", "रेणु", "Alok ki patni", "आलोक की पत्नी"], "eligible_couple", None, None, False),
        ]
        for household_id, household in enumerate(households, start=1):
            name, name_hi, aliases, category, month, age, vaccine_due = household
            dob = today - timedelta(days=age) if age is not None else None
            db.execute(
                "INSERT INTO households VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    household_id, name, name_hi, json.dumps(aliases, ensure_ascii=False),
                    category, month, dob.isoformat() if dob else None,
                    str(4100 + household_id), vaccine_due,
                ),
            )

        groups = [
            ("ANC", (7, 8, 9, 10), 20, ("bp_check", "ifa_tablets")),
            ("HBNC", (11, 12, 13, 14), 15, ("weight_check",)),
            ("IMMUNISATION", (15, 16, 17), 6, ("vaccine_given",)),
            ("FP_REFERRAL", (18,), 1, ("fp_service_done",)),
            ("FP_REFERRAL", (4, 19), 2, ("fp_counselling", "referral_slip")),
        ]
        for visit_type, household_ids, count, services in groups:
            for index in range(count):
                recorded_date = max(today.replace(day=1), today - timedelta(days=index + 1))
                household_id = household_ids[index % len(household_ids)]
                _, _, _, _, month, age, _ = households[household_id - 1]
                child_age = max(0, age - (today - recorded_date).days) if age is not None else None
                visit_id = db.execute(
                    """
                    INSERT INTO visits (household_id, visit_type, pregnancy_month, child_age_days,
                                        services_given, referral_made, visit_date)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        household_id, visit_type, month, child_age, json.dumps(services),
                        "referral_slip" in services, recorded_date.isoformat(),
                    ),
                ).lastrowid
                line_id = create_claim(
                    db, visit_id, household_id, visit_type, services,
                    f"{recorded_date.isoformat()}T00:00:00",
                )
                if index % 2 == 0:
                    db.execute(
                        "UPDATE claim_lines SET status = 'approved' WHERE id = ? AND status = 'awaiting_anm'",
                        (line_id,),
                    )
