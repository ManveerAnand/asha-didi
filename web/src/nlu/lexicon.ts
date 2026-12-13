// Port of backend/app/nlu/lexicon.py. Keep in step with it: backend/tests/test_nlu_parity.py compares both.
export type Span = readonly [number, number];
export type Words = readonly string[];

export const SYMPTOMS: Record<string, string> = {
  swelling: "sujan|soojan|sujjan|sujaan|sujal|sooj|suj gaya|suj gaye|suj gayi|suj gail|pair phool gaye|paon phool gaya|pair phoolal|pair sujal|god phoolal|phoolna|सूजन|सुजन|सूज|सूजा|सूजे|सूजल|फूलना|फूल गए|फूल गये|फूल गइल|पाँव फूलल|पाँव सूजल|पैर सूजल|पैर फूले|गोड़ फूलल",
  headache: "sir dard|sar dard|sir mein dard|sar me dard|sar mein dard|mathe mein dard|sar dukh|sir dukh|matha dukh|sar dukhta|sir dukhta|sir dukhat|matha dukhat|kapar dukhat|kapar darad|kapaar darad|kapar dard|matha dukhata|headache|सिर दर्द|सर दर्द|सिर में दर्द|सर में दर्द|सिरदर्द|माथे में दर्द|सिर दुख|सर दुख|माथा दुख|सिर दुखता|सर दुखता|माथा दुखता|माथा दुखत|कपार दरद|कपार दर्द|कपार दुखता|कपार दुखत",
  blurred_vision: "dhundhla|dhundla|dhundhali nazar|dhundhla dikh|aankhon se saaf nahi|blurred vision|धुंधला|धुँधला|धुंधली नज़र|धुंधलापन|साफ नहीं दिख|अँधेरा दिख|aankhon ke aage andhera|ankhon ke aage andhera|aankh ke aage andhera|aankhon ke samne andhera|aankhon mein andhera|andhera chha|andhera chhaa|aankhon ke aage dhundh|आँखों के आगे अँधेरा|आंखों के आगे अंधेरा|आँखों के सामने अँधेरा|आंखों के सामने अंधेरा|आँखों में अँधेरा|आंखों में अंधेरा|अंधेरा छा|अँधेरा छा|अंधेरा दिख",
  bleeding: "khoon|khun|khon|bleeding|raktasrav|khoon girat|khoon aawat|खून|ख़ून|ब्लीडिंग|रक्तस्राव|खून गिरता|खून गिरत|खून आवत",
  fits: "jhatka|jhatke|jhatakan|mirgi|daura|daure|fits|seizure|दौरा|दौरे|झटका|झटके|मिर्गी|फिट्स|behosh|behoshi|unconscious|बेहोश|बेहोशी",
  high_fever: "tez bukhar|tej bukhar|tez bukhaar|bahut bukhar|bahut tez bukhar|zyada bukhar|high fever|bahut taap|तेज बुखार|तेज़ बुखार|बहुत बुखार|बहुत तेज बुखार|बहुत तेज़ बुखार|ज़्यादा बुखार|तेज ताप|तेज़ ताप",
  severe_abdominal_pain: "pet mein bahut dard|pet me bahut dard|pet mein tez dard|pet me tez dard|pet mein tej dard|pet mein bahut tez dard|pet mein zyada dard|bahut tez pet dard|tez pet dard|severe abdominal pain|पेट में तेज दर्द|पेट में तेज़ दर्द|पेट में बहुत दर्द|पेट में बहुत तेज दर्द|पेट में बहुत तेज़ दर्द|पेट में ज़्यादा दर्द|बहुत तेज पेट दर्द|जोर का पेट दर्द|पेट में जोर का दरद",
  reduced_fetal_movement: "bachcha kam hil|baccha kam hil|bacha kam hil|bachha kam hil|bachcha nahi hil|bachcha nahin hil|baccha nahi hil|bacha nahi hil|bachcha hil nahi|bachwa hil nahi|bachcha hila nahi|bachcha ka hilna kam|pet mein bachcha nahi hil|pet mein hil nahi|pet mein nahi hil|pet me hil nahi|halchal kam|halchal nahi|movement kam|baby not moving|baby kam hil|हलचल कम|हलचल नहीं|बच्चा कम हिल|बच्चा नहीं हिल|बच्चा हिल नहीं|बच्चा हिला नहीं|पेट में बच्चा नहीं हिल|पेट में बच्चा हिल नहीं|पेट में हिल नहीं|पेट में नहीं हिल|बच्चे की हरकत कम|हरकत नहीं|bachcha hilta nahi|baccha hilta nahi|bacha hilta nahi|bachcha hilta dulta nahi|pet mein bachcha hilta nahi|pet mein hilta nahi|pet me hilta nahi|बच्चा हिलता नहीं|बच्चा हिलता डुलता नहीं|पेट में बच्चा हिलता नहीं|पेट में हिलता नहीं",
  high_bp: "bp zyada|bp jyada|bp jada|bp badha|bp badh|bp high|high bp|bp bahut|bp upar|bp ucha|bp uncha|blood pressure zyada|blood pressure high|blood pressure badha|बीपी ज्यादा|बीपी ज़्यादा|बीपी जादा|बीपी बढ़|बीपी बढा|बीपी हाई|हाई बीपी|बीपी बहुत|बीपी ऊपर|बीपी ऊंचा|बीपी ऊँचा|ब्लड प्रेशर ज्यादा|ब्लड प्रेशर बढ़|ब्लड प्रेशर हाई|रक्तचाप अधिक|रक्तचाप ज्यादा",
  fever: "bukhar|bukhaar|bukhara|bokhar|taap|tap|fever|deh garam|बुखार|बुख़ार|ताप|ज्वर|बोखार|देह गरम",
  not_feeding: "doodh nahi pi|doodh nahi pee|doodh nahin pi|doodh nahin pee|dudh nahi pi|dudh nahi pee|doodh na pi|dudh na pi|doodh na piye|dudh na piye|doodh na piyat|dudh na piyat|doodh naikhe pi|dudh naikhe pi|doodh naikhe piyat|dudh naikhe piyat|doodh nahi le|doodh nahi pita|doodh nahi peeta|doodh nahi piti|doodh pi nahi|doodh pee nahi|stanpan nahi|not feeding|दूध नहीं पी|दूध नही पी|दूध नहीं पीता|दूध नहीं पीती|दूध नहीं पिया|दूध नहीं ले|दूध पी नहीं|दूध ना पी|दूध नइखे पी|दूध नइखे पियत|दूध नइखे पीत|दूध ना पियत|दूध नहीं पियत|दूध नाहीं पी|स्तनपान नहीं|दूध नहीं पी रहा",
  fast_breathing: "tez saans|tej sans|tezi se saans|saans tez|saans tej|saans tez chalat|saans tej chalat|saans phool|sans ful|jaldi jaldi saans|fast breathing|तेज सांस|तेज साँस|तेज़ सांस|तेज़ साँस|सांस तेज|साँस तेज|साँस तेज चलत|सांस तेज चलत|सांस फूल|साँस फूल|जल्दी जल्दी सांस|जल्दी जल्दी साँस|साँस फूले|bachche ko saans lene mein dikkat|bachche ko saans lene mein takleef|bachcha saans nahi le pa|bachche ko saans nahi aa|bachche ki saans ukhad|baby ko saans lene mein dikkat|baby difficulty breathing|बच्चे को साँस लेने में तकलीफ|बच्चे को सांस लेने में तकलीफ|बच्चे को साँस लेने में दिक्कत|बच्चे को सांस लेने में दिक्कत|बच्चे को साँस नहीं आ|बच्चे को सांस नहीं आ|बच्चे की साँस उखड़|बच्चे की सांस उखड़",
  cold_body: "thanda|thandi|thandaa|thandha|cold body|deh thanda|deh thandha|badan thandha|ठंडा|ठण्डा|ठंढा|ठंडी|ठण्डी|देह ठंढा|बदन ठंढा",
  jaundice: "peela|pila|piliya|peeliya|peeli|pili|jaundice|पीलिया|पीला|पीली|पियर|पियराइल",
  lethargy: "sust|susti|sustee|bahut sota|jag nahi raha|jaag nahi|lethargic|lethargy|सुस्त|सुस्ती|बहुत सोता|जाग नहीं रहा|जाग नहीं रही|जगता नहीं|bachcha behosh|bachche ko behosh|bachcha behoshi|baby behosh|बच्चा बेहोश|बच्चे को बेहोश|बच्ची बेहोश|नवजात बेहोश|hilta dulta nahi|hilta nahi|hil dul nahi|hilna dulna band|bilkul nahi hilta|kuch hilta nahi|ang dhile|haath pair dhile|haath pair dhila|limbs limp|all limbs limp|हिलता डुलता नहीं|हिलता नहीं|हिल डुल नहीं|हिलना डुलना बंद|कुछ नहीं हिलता|अंग ढीले|हाथ पैर ढीले|हाथ पैर ढीला",
  umbilical_infection: "naabhi mein pus|nabhi se pus|naal mein pus|naal se pus|nabhi mein mawaad|nabhi se mawad|नाभि से मवाद|नाल से मवाद|नाभि में पस|नाभि से पस|naabhi mein peep|nabhi mein peep|nabhi me peep|nabhi se peep|nabhi lal|nabhi mein pus|naal se peep|naal mein peep|naal pak|nabhi pak|navel infection|umbilical infection|नाभि में पीप|नाभि से पीप|नाभि लाल|नाभि में मवाद|नाल में मवाद|नाल से पीप|नाल पक|नाभि पक|नाभि में संक्रमण|नाल में संक्रमण",
  foul_discharge: "badboo|badbu|badboodar|badbudar|badbu wala|badboo wala|bad smell|foul discharge|smelly discharge|बदबू|बदबूदार|दुर्गंध|दुर्गन्ध",
  excess_pads: "bahut pad|zyada pad|jyada pad|pad bheeg|pad bhig|bahut kapda|बहुत पैड|ज़्यादा पैड|ज्यादा पैड|पैड भीग|बहुत कपड़ा",
  low_feeding: "kam doodh pi|doodh kam pi|doodh kam pee|kam doodh pee|dudh kam pi|kam feed|कम दूध पी|दूध कम पी|दूध कम पीता|दूध कम पीती",
  low_urine: "peshab kam|kam peshab|pesab kam|susu kam|kam susu|पेशाब कम|कम पेशाब|पेसाब कम",
  very_low_weight: "bahut kam vajan|bahut kam wajan|vajan bahut kam|wajan bahut kam|बहुत कम वजन|वजन बहुत कम|वज़न बहुत कम|बहुत कम वज़न",
  chest_indrawing: "pasli chal|pasli chalna|pasli chalti|pasli chalat|pasli dhans|chhati andar|chhaati andar|chhati dhans|chest indrawing|पसली चल|पसली चलना|पसली चलती|पसली धंस|छाती अंदर|छाती धंस",
  low_bp: "bp kam|bp low|low bp|bp bahut kam|bp gira|bp gir gaya|bp neeche|bp niche|blood pressure kam|blood pressure low|बीपी कम|बीपी लो|लो बीपी|बीपी गिर|बीपी नीचे|ब्लड प्रेशर कम|ब्लड प्रेशर लो",
  severe_anaemia: "bahut khoon ki kami|khoon ki bahut kami|khun ki bahut kami|bahut anaemia|bahut anemia|severe anaemia|severe anemia|hb bahut kam|haemoglobin bahut kam|hemoglobin bahut kam|himoglobin bahut kam|बहुत खून की कमी|खून की बहुत कमी|एचबी बहुत कम|हीमोग्लोबिन बहुत कम|बहुत एनीमिया|गंभीर एनीमिया|खून की गंभीर कमी",
  breathlessness: "saans lene mein dikkat|saans lene mein takleef|saans lene me dikkat|saans lene me takleef|saans lene mein mushkil|saans mein takleef|saans mein dikkat|saans nahi aa rahi|saans nahi aati|saans nahi le pa|saans ukhad|dam ghut|breathless|breathlessness|difficulty breathing|difficulty in breathing|shortness of breath|breathing problem|साँस लेने में तकलीफ|सांस लेने में तकलीफ|साँस लेने में दिक्कत|सांस लेने में दिक्कत|साँस लेने में मुश्किल|सांस लेने में मुश्किल|साँस में तकलीफ|सांस में तकलीफ|साँस नहीं आ रही|सांस नहीं आ रही|साँस नहीं आती|सांस नहीं आती|साँस उखड़|सांस उखड़|दम घुट",
  persistent_vomiting: "baar baar ulti|bar bar ulti|lagataar ulti|lagatar ulti|har baar ulti|ulti ruk nahi|ulti nahi ruk|ulti band nahi|kuch nahi tikta|kuch bhi nahi tikta|khana nahi tikta|sab kuch ulti|bahut zyada ulti|persistent vomiting|excessive vomiting|vomiting everything|बार बार उल्टी|लगातार उल्टी|हर बार उल्टी|उल्टी रुक नहीं|उल्टी नहीं रुक|उल्टी बंद नहीं|कुछ नहीं टिकता|कुछ भी नहीं टिकता|खाना नहीं टिकता|सब कुछ उल्टी|बहुत ज़्यादा उल्टी|बहुत ज्यादा उल्टी",
  water_leaking: "pani tut|pani nikal|pani beh|pani bah|pani ris|pani leak|pani jaisa|pani chhut|pani ki thaili|thaili fat|bag of waters|waters broke|water broke|पानी टूट|पानी निकल|पानी बह|पानी रिस|पानी जैसा|पानी लीक|पानी छूट|पानी की थैली|थैली फट",
  heavy_bleeding: "bahut khoon|zyada khoon|jyada khoon|khoon bahut|khoon zyada|khoon jyada|bahut zyada khoon|heavy bleeding|excessive bleeding|bahut bleeding|zyada bleeding|khoon band nahi|khoon ruk nahi|khoon nahi ruk|khoon nahi tham|khoon tham nahi|बहुत खून|ज़्यादा खून|ज्यादा खून|खून बहुत|खून ज़्यादा|खून ज्यादा|बहुत ब्लीडिंग|ज़्यादा ब्लीडिंग|ज्यादा ब्लीडिंग|खून बंद नहीं|खून रुक नहीं|खून नहीं रुक|खून नहीं थम|खून थम नहीं|बहुत रक्तस्राव",
  baby_fits: "bachche ko daure|bachche ko daura|bachche ko jhatke|bachche ko jhatka|bachche ko fits|bachche ko mirgi|bachcha jhatke|bachche ke jhatke|bachchi ko daure|bachchi ko jhatke|bachchi ko fits|baby ko fits|baby ko daure|baby ko jhatke|baby seizure|newborn seizure|bachche ke haath pair akad|haath pair akad|बच्चे को दौरे|बच्चे को दौरा|बच्चे को झटके|बच्चे को झटका|बच्चे को फिट्स|बच्चे को मिर्गी|बच्चा झटके|बच्चे के झटके|बच्ची को दौरे|बच्ची को झटके|बच्ची को फिट्स|बेबी को फिट्स|बच्चे के हाथ पैर अकड़|हाथ पैर अकड़",
  weak_cry: "rona kamzor|kamzor rona|rona band|rona nahi|rota nahi|roti nahi|ro nahi raha|ro nahi rahi|roya nahi|roi nahi|rona kam|awaaz nahi|aawaz nahi|cry weak|weak cry|not crying|रोना कमज़ोर|रोना कमजोर|कमज़ोर रोना|कमजोर रोना|रोना बंद|रोना नहीं|रोता नहीं|रोती नहीं|रो नहीं रहा|रो नहीं रही|रोया नहीं|रोई नहीं|आवाज़ नहीं|आवाज नहीं",
  baby_bleeding: "naak se khoon|nak se khoon|naak mein khoon|munh se khoon|muh se khoon|mooh se khoon|potty mein khoon|potty me khoon|potty se khoon|tatti mein khoon|tatti me khoon|latrine mein khoon|stool mein khoon|stool me khoon|pakhane mein khoon|mal mein khoon|khoon wali potty|khoon wali tatti|blood in stool|bleeding from nose|bleeding from mouth|नाक से खून|नाक में खून|मुँह से खून|मुंह से खून|पॉटी में खून|पॉटी से खून|टट्टी में खून|पाखाने में खून|मल में खून|स्टूल में खून|खून वाली पॉटी|खून वाली टट्टी",
  cord_bleeding: "naal se khoon|naal mein khoon|naal ka khoon|naabhi se khoon|nabhi se khoon|nabhi mein khoon|cord bleeding|cord se khoon|नाल से खून|नाल में खून|नाल का खून|नाभि से खून|नाभि में खून",
  many_pustules: "bahut phunsi|bahut phunsiyan|zyada phunsi|zyada phunsiyan|jyada phunsi|bahut phode|bada phoda|bade phode|badi phunsi|dus se zyada phunsi|badan par phunsiyan|badan mein phunsiyan|big boil|many pustules|pus wale daane|peep wale daane|peep wali phunsi|बहुत फुंसी|बहुत फुंसियां|बहुत फुंसियाँ|ज़्यादा फुंसी|ज्यादा फुंसी|बड़ा फोड़ा|बड़े फोड़े|बड़ी फुंसी|दस से ज़्यादा फुंसी|बदन पर फुंसियां|बदन पर फुंसियाँ|पीप वाले दाने|मवाद वाले दाने|पस वाले दाने",
  eye_pus: "aankh mein peep|aankhon mein peep|aankh se peep|aankhon se peep|aankh mein pus|aankh se pus|aankh chipak|aankhen chipak|aankh lal|aankhen lal|aankhon mein laali|aankh mein laali|aankh mein infection|eye pus|eye discharge|pus in eye|आँख में पीप|आँखों में पीप|आँख से पीप|आँखों से पीप|आँख में पस|आँख में मवाद|आँख चिपक|आँखें चिपक|आँख लाल|आँखें लाल|आँखों में लाली|आँख में लाली|आँख में इन्फेक्शन",
};

export const SERVICES: Record<string, string> = {
  ifa_tablets: "iron ki goli|iron wali goli|iron goli|ifa|ifa tablets|lohe ki goli|iron ki goli dehni|goli de dehni|आयरन की गोली|आयरन वाली गोली|आयरन गोली|आइरन की गोली|आयरन की गोली देहनी|आईएफए|आई एफ ए|लोहे की गोली",
  tt_injection: "tt injection|tt ka tika|tt ka teeka|tt teeka|tt tika|tt|tetanus|td injection|टीटी|टी टी|टिटनेस|टेटनस|टीडी",
  bp_check: "bp check|bp naap|bp dekha|bp dekhni|bp jaanchal|bp liya|blood pressure check|blood pressure naap|बीपी चेक|बी पी चेक|बीपी नापा|बी पी नापा|बीपी लिया|बीपी देखनी|बीपी जाँचल|ब्लड प्रेशर चेक|ब्लड प्रेशर नापा|bp चेक|bp नापा",
  weight_check: "vajan|wajan|vazan|wazan|weight check|weighed|वजन|वज़न|वेट चेक|तौल|वजन कइनी",
  vaccine_given: "tika|teeka|tikakaran|tika lag gail|teeka lag gail|vaccine|vaccination|polio|bcg|टीका|टिका|टीकाकरण|टीका लग गइल|वैक्सीन|वैक्सिन|वेक्सीन|पोलियो|बीसीजी",
  fp_counselling: "fp counselling|fp counseling|fp samjhaya|parivar niyojan samjhaya|family planning advice|परिवार नियोजन समझाया|एफपी सलाह",
  fp_service_done: "fp service done|nirdharit seva ho gayi|परिवार नियोजन सेवा हो गई",
  referral_slip: "referral slip|refer slip|refer ki parchi|refer parchi|referral parchi|referal slip|रेफरल स्लिप|रेफर स्लिप|रेफर की पर्ची|रेफरल पर्ची|रेफर पर्ची|रेफ़रल पर्ची",
};

export const PREGNANCY_DANGER_CUES = new Set([
  "fits", "bleeding", "blurred_vision", "reduced_fetal_movement", "swelling", "severe_abdominal_pain", "high_bp",
  "heavy_bleeding", "water_leaking",
]);
export const PREGNANCY = "pregnant|pregnancy|garbhavati|garbhvati|garbhwati|garbh|garbh se|hamil|anc|antenatal|baccha pet mein|bachcha pet mein|bachcha pet me|pet mein bachcha|pet me bachcha|pet mein bachwa|गर्भवती|गर्भवति|गर्भावस्था|गर्भ|हमिल|प्रेग्नेंट|प्रेगनेंट|प्रेग्नेंसी|एएनसी|ए एन सी|पेट में बच्चा|बच्चा पेट में|पेट में बच्चवा|बच्चवा पेट में|गाभिन";
export const NEWBORN = "bachcha|bachche|baccha|bacche|bacha|bache|bachha|bachhe|bachwa|bachchi|bacchi|bachi|baby|newborn|hbnc|navjaat|navjat|janam|बच्चा|बच्चे|बच्चवा|बच्ची|लइकी|बेबी|नवजात|नवजात शिशु|जन्म|एचबीएनसी|एच बी एन सी|लइका";
export const IMMUNISATION = SERVICES.vaccine_given + "|immunisation|immunization|टीकाकरण";
export const FP_METHOD = "copper t|coppert|koper t|कॉपर टी|कापर टी|कोपर टी|कॉपरटी|nasbandi|nas bandi|नसबंदी|नस बंदी|antara|antra|अंतरा|अन्तरा|अंतराल की गोली|garbh nirodhak goli|garbhnirodhak goli|गर्भनिरोधक गोली|spacing pill|spacing ki goli|chhaya goli|छाया गोली|iucd|आईयूसीडी";
export const FP_CONTEXT = FP_METHOD + "|fp|parivar niyojan|pariwaar niyojan|parivaar niyojan|family planning|spacing|परिवार नियोजन|फैमिली प्लानिंग|एफपी";
export const OTHER_VISIT = "other visit|general visit|routine visit|aam mulaqat|सामान्य मुलाकात|सामान्य भेंट";
export const FP_DONE = "laga|lagi|lag gaya|lag gayi|lag gail|lagal|lagwa liya|lagwa li|lagwa diya|laga diya|ho gayi|ho gai|ho gaya|ho gail|karwa li|karwa liya|kara li|kara liya|kar diya|shuru ki|done|inserted|लगा|लगी|लग गया|लग गई|लग गयी|लग गइल|लगल|लगवा लिया|लगवा ली|लगवा दिया|लगा दिया|हो गई|हो गयी|हो गया|हो गइल|करवा ली|करा ली|करा लिया|कर दी|शुरू की";
export const COUNSELLED = "bataya|samjhaya|salah di|baat ki|counselled|counseled|batavle|बताया|समझाया|सलाह दी|बात की|बतवले";
export const REFERRAL_DONE = "refer kiya|refer ki|refer kar diya|referred|phc bheja|health centre bheja|रेफर किया|रेफ़र किया|रेफर कर दिया|पीएचसी भेजा|phc भेजा|स्वास्थ्य केंद्र भेजा";
export const PLANNED = "ke liye|liye|ke khatir|lagwana|lagwana hai|lagwana tha|lagana|lagana hai|lagna hai|karana|karani hai|karwana|karwana hai|karvani hai|dena hai|deni hai|dilana hai|due|pending|scheduled|lagne wala|के लिए|के खातिर|लगवाना|लगवानी|लगाना|लगना|कराना|करानी|करवाना|करवानी|देना है|देनी है|देना बा|लगने वाला|बाकी|देनी थी";
export const NEGATIONS = new Set("nahi nahin nai na naa no not none without nahiin nhi nahee nahiye naikhe naikhi naikhan नहीं नही न ना नाही नाहीं नइखे नइखी नइखन बिना".split(" "));
export const NEGATION_FILLERS = new Set("hai hain tha thi the ba baa bate hau rahe raha rahi rahal gaya gayi gaye bhi bilkul koi ab abhi kuch ka ki ke ko mein me kauno abahi है हैं था थी थे बा बाटे हउ रहे रहा रही रहल गया गई गए गये भी बिल्कुल कोई अब अभी कुछ का की के को में कौनो".split(" "));
export const BOUNDARY = new Set("| aur or and par lekin magar but balki sirf only और या पर लेकिन मगर बल्कि सिर्फ केवल".split(" "));
const COPULAS = new Set("hai hain tha thi ba baa bate hau है हैं था थी बा बाटे हउ".split(" "));
const LONG_VOWELS: Record<string, string> = { a: "a", e: "i", i: "i", o: "u", u: "u" };

const tokenCache = new Map<string, string>();
export function normalizeToken(token: string): string {
  let folded = tokenCache.get(token);
  if (folded === undefined) {
    folded = token.normalize("NFKC").toLowerCase().replace(/[़ँं]/gu, "")
      .replace(/([aeiou])\1+/g, (_, vowel: string) => LONG_VOWELS[vowel]).replaceAll("w", "v").replaceAll("sh", "s");
    tokenCache.set(token, folded);
  }
  return folded;
}

export function normalizedSet(forms: string): Set<string> {
  return new Set(forms.split(/\s+/).filter(Boolean).map(normalizeToken));
}

export const isDecimal = (char: string) => /^\p{Nd}$/u.test(char);

export function tokenize(text: string): string[] {
  const chars = Array.from(text.normalize("NFKC").toLowerCase());
  let out = "";
  chars.forEach((char, i) => {
    if (/[\p{L}\p{M}\p{N}]/u.test(char)) out += char;
    else if (".-/–".includes(char) && i > 0 && i < chars.length - 1 && isDecimal(chars[i - 1]) && isDecimal(chars[i + 1])) out += char;
    else if (",;.!?।॥\n".includes(char)) out += " | ";
    else if (char !== "‌" && char !== "‍") out += " ";
  });
  return out.split(/\s+/).filter(Boolean);
}

const phraseCache = new Map<string, string[][]>();
function phrases(forms: string): string[][] {
  let found = phraseCache.get(forms);
  if (!found) {
    const unique = new Map<string, string[]>();
    for (const form of forms.split("|")) {
      const phrase = tokenize(form).map(normalizeToken);
      if (phrase.length) unique.set(phrase.join(" "), phrase);
    }
    found = [...unique.values()];
    phraseCache.set(forms, found);
  }
  return found;
}

export function tokenMatches(a: string, b: string): boolean {
  if (a === b) return true;
  if (Math.min(a.length, b.length) < 5 || Math.abs(a.length - b.length) > 1) return false;
  if (a.length > b.length) [a, b] = [b, a];
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return a.slice(i + (a.length === b.length ? 1 : 0)) === b.slice(i + 1);
  }
  return true;
}

// Spans are kept unique by "start,end".
export const key = ([start, end]: Span) => `${start},${end}`;
export function uniq(spans: Iterable<Span>): Span[] {
  const map = new Map<string, Span>();
  for (const span of spans) map.set(key(span), span);
  return [...map.values()];
}
export const hasSpan = (spans: readonly Span[], span: Span) => spans.some(([a, b]) => a === span[0] && b === span[1]);

export function mentions(words: Words, forms: string, fuzzy = false): Span[] {
  const folded = words.map(normalizeToken);
  const matches: Span[] = [];
  for (const phrase of phrases(forms)) {
    for (let i = 0; i <= folded.length - phrase.length; i++) {
      const span = folded.slice(i, i + phrase.length);
      if (span.every((word, j) => word === phrase[j]) || (fuzzy && span.every((word, j) => tokenMatches(word, phrase[j])))) {
        matches.push([i, i + phrase.length]);
      }
    }
  }
  return uniq(matches);
}

export const contains = (words: Words, forms: string) => mentions(words, forms).length > 0;

export function trailingNegation(words: Words, end: number, stop: number, fillers = NEGATION_FILLERS, window = 4): number | null {
  for (let i = end; i < Math.min(stop, end + window); i++) {
    const word = words[i];
    if (NEGATIONS.has(word)) {
      // A clause-final "hai na" is a conversational tag. "Bukhar na ba" still denies fever.
      if (["na", "naa", "न", "ना"].includes(word) && i > end && COPULAS.has(words[i - 1])
        && (i + 1 === words.length || BOUNDARY.has(words[i + 1]))) return null;
      return i;
    }
    if (!fillers.has(word)) break;
  }
  return null;
}

export function affirmed(words: Words, [start, end]: Span, others: readonly Span[]): boolean {
  let stop = Math.min(words.length, ...others.filter(([left]) => left >= end).map(([left]) => left));
  if (trailingNegation(words, end, stop) !== null) return false;
  stop = Math.max(0, ...others.filter(([, right]) => right <= start).map(([, right]) => right));
  for (let i = start - 1; i > Math.max(stop - 1, start - 4); i--) {
    const word = words[i];
    if (NEGATIONS.has(word)) return i > 0 && !BOUNDARY.has(words[i - 1]);
    if (!NEGATION_FILLERS.has(word)) break;
  }
  return true;
}

// Screen and house requests; mirrors NAV_TARGETS and friends in backend/app/nlu/lexicon.py.
export const NAV_TARGETS: Record<string, string> = {
  settings: "settings setting सेटिंग सेटिंग्स सैटिंग",
  anm: "supervisor anm manzoori manjoori approval approvals सुपरवाइज़र सुपरवाइजर एएनएम मंज़ूरी मंजूरी",
  home: "home होम",
  back: "wapas vapas peeche piche pichhe back वापस वापिस पीछे",
};
export const NAV_FILLERS = "didi ji please zara jara mujhe pe par ko me mein wala wali vala vali wale ka ki ke screen page jao jaiye jaana jana chalo chaliye chal kholo kholiye khol do dijiye de dikhao dikhaiye dikha le lo lijiye karo kar open go show the to दीदी जी प्लीज़ ज़रा जरा मुझे पे पर को में वाला वाली वाले का की के स्क्रीन पेज जाओ जाइए जाइये जाना चलो चलिए चल खोलो खोलिए खोल दो दीजिए दे दिखाओ दिखाइए दिखाइये दिखा ले लो लीजिए करो";
export const ASK_MORE = "kholkar|khol kar|khol ke|kholke|bataun|bataoon|dikhaun|dikhaoon|खोलकर|खोल कर|खोल के|खोलके|बताऊँ|बताऊं|बताउं|दिखाऊँ|दिखाऊं";
export const OPEN_CUES = ASK_MORE + "|kholo|kholiye|kholen|kholein|khol do|khol dijiye|khol|खोलो|खोलिए|खोलें|खोल दो|खोल दीजिए|खोल";
export const HOUSE_SHOW = "ghar dikhao|ghar dikhaiye|घर दिखाओ|घर दिखाइए";
export const REPORT_CUES = "report|jaankari|jankari|detail|details|pichli visit|pichhli visit|pichle visit|pichli mulaqat|pichhli mulaqat|last visit|purani visit|purana visit|puraani visit|purani mulaqat|purane visit|pehle wali visit|pehle vali visit|pichhla visit|पुरानी विज़िट|पुरानी विजिट|पुराना विज़िट|पुराना विजिट|पुराने विजिट|पुरानी मुलाकात|पहले वाली विजिट|पहले वाली विज़िट|पुराना visit|पुरानी visit|पुराने visit|पहले वाली visit|पिछला विजिट|पिछला visit|पिछली visit|रिपोर्ट|जानकारी|डिटेल|डिटेल्स|पिछली विज़िट|पिछली विजिट|पिछली मुलाकात";
export const ASK_CUES = ASK_MORE + "|dikhao|dikhaiye|dikha|batao|bataiye|bata|sunao|sunaiye|kholo|kholiye|dekhna|dekhni|dekho|chahiye|kya|show|open|दिखाओ|दिखाइए|दिखा|बताओ|बताइए|बता|सुनाओ|सुनाइए|खोलो|खोलिए|देखना|देखनी|देखो|चाहिए|क्या";
export const TOLD_VERBS = "di|diya|diye|li|liya|kiya|gayi|gaya|thi|hui|दी|दिया|दिए|ली|लिया|किया|गई|गया|थी|हुई";
export const REPORT_FILLERS = "didi ji please zara jara mujhe pe par ko me mein wala wali vala vali wale ka ki ke screen page jao jaiye jaana jana chalo chaliye chal kholo kholiye khol do dijiye de dikhao dikhaiye dikha le lo lijiye karo kar open go show the to दीदी जी प्लीज़ ज़रा जरा मुझे पे पर को में वाला वाली वाले का की के स्क्रीन पेज जाओ जाइए जाइये जाना चलो चलिए चल खोलो खोलिए खोल दो दीजिए दे दिखाओ दिखाइए दिखाइये दिखा ले लो लीजिए करो report jaankari jankari detail details pichli pichhli pichle last visit mulaqat uska uski uske unka unki unke iska iski iske hai kya batao bataiye bata sunao sunaiye dekhna dekhni dekho chahiye mein रिपोर्ट जानकारी डिटेल डिटेल्स पिछली विज़िट विजिट मुलाकात उसका उसकी उसके उनका उनकी उनके इसका इसकी इसके है क्या बताओ बताइए बता सुनाओ सुनाइए देखना देखनी देखो चाहिए";
