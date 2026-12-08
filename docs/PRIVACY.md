# गोपनीयता सूचना / Privacy Notice — ASHA Didi

*अंतिम अद्यतन / Last updated: 8 December 2026*

---

## हिंदी (सरल भाषा में)

### 1. आशा दीदी क्या जानकारी रखती है?
आशा दीदी केवल वही जानकारी रखती है जो घर की जाँच (ANC, HBNC, टीकाकरण, परिवार नियोजन) और एनएचएम (NHM) प्रोत्साहन दावे के लिए ज़रूरी है:
- महिला/परिवार का नाम, पति/पिता का नाम, टोला, और फ़ोन के **केवल आख़िरी 4 अंक**। आधार संख्या या पूरा फ़ोन नंबर **नहीं** लिया जाता।
- जाँच के लक्षण, बीपी/बुखार/वज़न जैसी रीडिंग, दी गई सेवाएँ, और रेफ़रल की स्थिति।
- जब इंटरनेट बंद हो, तब आपकी जाँच और आवाज़ की रिकॉर्डिंग आपके फ़ोन (IndexedDB) में सुरक्षित रहती है और नेट आते ही सर्वर पर भेज दी जाती है।

### 2. आपकी आवाज़ कहाँ जाती है?
- **आवाज़ पहचान (STT) और हिंदी आवाज़ (TTS):** आपकी बोली गई आवाज़ **Sarvam AI (भारत)** के सर्वर पर भेजी जाती है ताकि हिंदी/भोजपुरी को समझा जा सके। Sarvam AI भारत में डेटा रेज़िडेंसी और ISO 27001 मानकों का पालन करता है।
- **बातचीत की समझ (वैकल्पिक AI):** आसान और तय वाक्यों का जवाब ऐप के अपने नियमों से यहीं बनता है। जटिल वाक्यों के लिए डेमो मोड में Google Gemini API का उपयोग हो सकता है (जो ग्लोबल सर्वर पर चल सकता है)। किसी भी असली सरकारी/एनजीओ पायलट में वास्तविक मरीज़ डेटा के साथ केवल भारत-आधारित प्रोसेसर (Sarvam AI या Google Cloud Vertex AI `asia-south1` मुंबई) का उपयोग किया जाना चाहिए।
- **लॉग में गोपनीयता:** सर्वर लॉग में आपकी बोली गई बात (transcript), नाम या स्वास्थ्य जानकारी **नहीं** लिखी जाती।

### 3. सहमति और बच्चों का डेटा (DPDP Act 2023 / Rules 2025)
- माइक दबाकर बोलना और जानकारी पढ़कर सुनाने के बाद **"हाँ, लिख दीजिए"** कहना आपकी स्पष्ट सहमति है। आप कभी भी रोक सकती हैं या जाँच रद्द कर सकती हैं।
- नवजात और बच्चों (18 वर्ष से कम) की जाँच की जानकारी केवल माता-पिता/अभिभावक की मौजूदगी में स्वास्थ्य देखभाल (HBNC/टीकाकरण) के लिए दर्ज की जाती है। ऐप कोई विज्ञापन, ट्रैकिंग या प्रोफ़ाइलिंग **नहीं** करता।
- **चेतावनी:** आशा दीदी कोई डॉक्टर या निदान (diagnosis) प्रणाली नहीं है। ख़तरे के संकेत केवल तय सरकारी नियमों से दिखते हैं — अंतिम निर्णय हमेशा आशा/एएनएम/डॉक्टर का होता है।

### 4. डेटा कितने दिन रहता है और इसे कैसे मिटाएँ?
- **डेटा अवधि (Retention):** डेमो मोड में निष्क्रिय वर्कस्पेस **1 दिन** (24 घंटे) बाद अपने आप मिट जाते हैं (`DATA_RETENTION_DAYS` सेटिंग द्वारा नियंत्रित)।
- **अपना डेटा तुरंत मिटाएँ:** आप सेटिंग्स में **"मेरा डेटा मिटाएँ"** चुनकर (या `DELETE /api/workspace` से) अपना सारा डेटा तुरंत और स्थायी रूप से मिटा सकती हैं।

### 5. डेटा सुरक्षा और उल्लंघन सूचना
- सभी संचार HTTPS पर एन्क्रिप्टेड होते हैं, एएनएम स्क्रीन के लिए पिन सुरक्षा (`ANM_PIN`) उपलब्ध है, और बैकअप सुरक्षित रूप से लिए जा सकते हैं।
- यदि कभी किसी डेटा सुरक्षा उल्लंघन (data breach) का पता चलता है, तो DPDP नियम 2025 (नियम 7) के अनुसार प्रभावित उपयोगकर्ताओं को बिना देरी के और भारत के डेटा संरक्षण बोर्ड (DPBI) को **72 घंटे** के भीतर सूचित किया जाएगा।

---

## English (Plain Language)

### 1. What ASHA Didi Stores (Data Minimisation)
ASHA Didi stores only the minimum fields required for home-visit registers (ANC, HBNC, immunisation, family planning) and NHM incentive claims:
- Household name, relative's name, tola/landmark, and **only the last 4 digits** of a phone number. No Aadhaar numbers or full phone numbers are collected.
- Visit observations, readings (BP, temperature, weight, Hb, HBNC counts), services delivered, and PHC referral status.
- When offline, queued visits and optional voice recordings remain in your phone's local browser storage (IndexedDB) until connectivity returns and sync completes.

### 2. Where Voice Audio & Text Go (Data Residency)
- **Speech-to-Text (STT) & Text-to-Speech (TTS):** Audio is processed by **Sarvam AI** (sovereign India AI infrastructure, India data residency, ISO 27001:2022). When Sarvam is offline or out of credits, the app uses pre-baked local Bulbul audio clips and phone-local capture.
- **Language Understanding:** Unambiguous visits, safety rules, and incentive math run deterministically on our server with zero external calls. Free-form colloquial sentences may call the Google Gemini Developer API in the public hackathon demo (which does not guarantee India-only processing). **Before any real-patient clinical pilot**, deploy with Sarvam-only or Google Cloud Vertex AI pinned to India (`asia-south1` Mumbai) under a DPA.
- **No PHI in Logs:** Server logs emit structured JSON metadata (`request_id`, latency, provider name) and explicitly redact transcripts, names, audio, and credentials.

### 3. Consent, Children's Data & AI Human Oversight
Aligned with India's **DPDP Act 2023**, **DPDP Rules 2025**, **ABDM Health Data Management Policy**, and **ICMR Ethical Guidelines for AI in Healthcare (2023)**:
- **Informed Consent:** Recording begins only when you tap the microphone, and no visit is saved until ASHA Didi reads back every field and you explicitly confirm.
- **Children's Data (< 18 years):** Newborn/child visit records are collected strictly for public-health home care (HBNC/immunisation) in the presence of a parent/guardian. There is **zero** advertising, behavioural tracking, or third-party analytics.
- **Human-in-the-Loop Safety:** Danger alerts come strictly from a fixed deterministic rule table (`danger_rules.json`), never from a generative model. ASHA Didi does not diagnose or prescribe; clinical decisions rest with the ASHA, ANM, and PHC medical officer.

### 4. Retention & Right to Erasure
- **Automatic Retention Sweep:** Demo workspaces are automatically purged after `DATA_RETENTION_DAYS` of inactivity (default: **1 day**).
- **Delete My Data:** Use **Settings → Delete my data** in the app, or send `DELETE /api/workspace` with your workspace header/cookie, to permanently erase your SQLite workspace immediately.

### 5. Security & Breach Notification
- Responses include strict security headers (`Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`), request body limits, in-process rate limiting, and optional PIN protection (`ANM_PIN`) for ANM supervisor routes.
- In the event of a personal data breach in a pilot/production deployment, affected individuals will be notified without undue delay in plain Hindi/English and the **Data Protection Board of India (DPBI)** will be notified within **72 hours** per Rule 7 of the DPDP Rules 2025.

### 6. Demo Disclaimer & Contact
The public deployment at `asha-didi.onrender.com` uses **invented demo households** (Bakraur village, Gaya) and sample/NHM 2025-26 rates for demonstration only. Do not enter real patient identities on the public demo server. For privacy or erasure inquiries on a deployment, contact the deploying health programme administrator or open an issue at `github.com/ManveerAnand/asha-didi`.
