import os, sys, json, tempfile
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")
sys.path.insert(0, ".")
from fastapi.testclient import TestClient
from app.main import app
c = TestClient(app); c.__enter__()
H = {h["name"]: h for h in c.get("/api/households").json()}
cases = [  # (utterance, expected beneficiary, visit_type, required symptoms, forbidden symptoms, month)
 ("सुनीता देवी के घर गए थे सात महीने का गर्भ है पैर में सूजन है और सिर में दर्द रहता है", "Sunita Devi","ANC",{"swelling","headache"},set(),7),
 ("सुनीता को सातवां महीना चल रहा है पैर फूल गए हैं", "Sunita Devi","ANC",{"swelling"},set(),7),
 ("Sunita ka satvan mahina hai, pair suj gaye hain, sar dukh raha hai", "Sunita Devi","ANC",{"swelling","headache"},set(),7),
 ("ललिता चार महीने बीपी चेक किया आयरन की गोली दी", "Lalita Devi","ANC",set(),{"headache","swelling"},4),
 ("ललिता को बुखार नहीं है सब ठीक है चार महीने", "Lalita Devi","ANC",set(),{"high_fever","fever"},4),
 ("लालिता 4 महीने वजन लिया", "Lalita Devi","ANC",set(),set(),4),
 ("रेखा के बच्चे को बुखार है दूध नहीं पी रहा", "Rekha Kumari","HBNC",{"fever","not_feeding"},set(),None),
 ("रेखा कुमारी का बच्चा ठीक है दूध पी रहा है", "Rekha Kumari","HBNC",set(),{"not_feeding","fever"},None),
 ("rekha ke baby ki saans tez chal rahi hai aur sharir thanda hai", "Rekha Kumari","HBNC",{"fast_breathing","cold_body"},set(),None),
 ("अंजलि को आज टीका लगाया", "Anjali","IMMUNISATION",set(),set(),None),
 ("अंजली को पोलियो की दवा और टीका दिया", "Anjali","IMMUNISATION",set(),set(),None),
 ("पूजा देवी का कॉपर टी लग गया", "Pooja Devi","FP_REFERRAL",set(),set(),None),
 ("pooja ki nasbandi ho gayi", "Pooja Devi","FP_REFERRAL",set(),set(),None),
 ("सुनीता को आठ महीने खून आ रहा है", "Sunita Devi","ANC",{"bleeding"},set(),8),
 ("sunita ko chakkar aur aankhon ke aage dhundhla dikh raha hai saat mahine", "Sunita Devi","ANC",{"blurred_vision"},set(),7),
 ("सुनीता बच्चा पेट में हिल नहीं रहा सात महीने", "Sunita Devi","ANC",{"reduced_fetal_movement"},set(),7),
 ("सुनीता को झटके आए", "Sunita Devi","ANC",{"fits"},set(),None),
]
fails = 0
for u, name, vt, need, forbid, month in cases:
    d = c.post("/api/visits/draft", json={"transcript": u}).json()
    f = d["fields"]; s = set(f["symptoms"])
    probs = []
    if f["beneficiary_name"] != name: probs.append(f"name={f['beneficiary_name']} cands={[x['name'] for x in d['candidates']]}")
    if f["visit_type"] != vt: probs.append(f"type={f['visit_type']}")
    if not need <= s: probs.append(f"missing {need - s}")
    if s & forbid: probs.append(f"false {s & forbid}")
    if month and f["pregnancy_month"] != month: probs.append(f"month={f['pregnancy_month']}")
    fails += bool(probs)
    print(("FAIL " if probs else "ok   ") + u[:60], "|", "; ".join(probs), "|", f["services_given"])
for t in ["आज कहाँ जाना है","aaj kis ghar jana hai","मेरा हिसाब","is mahine kitna paisa bana","हां सही है","जी हाँ","नहीं गलत है","haan ji","bilkul sahi"]:
    print("intent", t, "->", c.post("/api/intent", json={"transcript": t}).json()["intent"])
print("FAILS", fails, "of", len(cases))
