"""Modules 4 and 5 - starter content for the symptom guide and the multilingual knowledge base.

General awareness information only. Have a doctor review it before real-world use.
`kind` is "symptom" (symptom guide) or "info" (disease awareness, prevention, maternal care...).
"""

SEED = [
    {"key": "fever", "kind": "symptom", "category": "disease", "tags": "fever,temperature",
     "en": ("Fever", "Fever is the body's response to an infection. Rest, drink plenty of fluids and wear light clothes. See a doctor if the fever lasts more than 3 days, is very high, or comes with a rash, severe headache, breathing trouble or confusion. A fever in a baby under 3 months always needs a doctor."),
     "hi": ("बुखार", "बुखार संक्रमण के प्रति शरीर की प्रतिक्रिया है। आराम करें, खूब तरल पदार्थ पिएँ और हल्के कपड़े पहनें। यदि बुखार 3 दिन से अधिक रहे, बहुत तेज़ हो, या दाने, तेज़ सिरदर्द, साँस लेने में तकलीफ़ या भ्रम के साथ हो तो डॉक्टर को दिखाएँ। 3 महीने से छोटे शिशु को बुखार हो तो हमेशा डॉक्टर को दिखाएँ।"),
     "bn": ("জ্বর", "জ্বর সংক্রমণের বিরুদ্ধে শরীরের প্রতিক্রিয়া। বিশ্রাম নিন, প্রচুর তরল পান করুন এবং হালকা পোশাক পরুন। জ্বর ৩ দিনের বেশি থাকলে, খুব বেশি হলে, বা ফুসকুড়ি, তীব্র মাথাব্যথা, শ্বাসকষ্ট বা বিভ্রান্তির সঙ্গে হলে ডাক্তার দেখান। ৩ মাসের কম বয়সী শিশুর জ্বর হলে সবসময় ডাক্তার দেখান।")},
    {"key": "cough", "kind": "symptom", "category": "disease", "tags": "cough,cold,tb",
     "en": ("Cough", "A cough is often caused by a cold or infection and usually settles within 1 to 2 weeks. Drink warm fluids and rest. See a doctor if the cough lasts more than 2 weeks, brings up blood, or comes with fever, weight loss or breathing difficulty, because a TB test may be needed."),
     "hi": ("खाँसी", "खाँसी अक्सर सर्दी या संक्रमण से होती है और आमतौर पर 1 से 2 सप्ताह में ठीक हो जाती है। गुनगुने तरल पदार्थ पिएँ और आराम करें। यदि खाँसी 2 सप्ताह से अधिक रहे, खून आए, या बुखार, वज़न घटने या साँस की तकलीफ़ के साथ हो तो डॉक्टर को दिखाएँ, क्योंकि टीबी की जाँच की ज़रूरत हो सकती है।"),
     "bn": ("কাশি", "কাশি প্রায়ই সর্দি বা সংক্রমণে হয় এবং সাধারণত ১ থেকে ২ সপ্তাহে ভালো হয়ে যায়। উষ্ণ তরল পান করুন ও বিশ্রাম নিন। কাশি ২ সপ্তাহের বেশি থাকলে, রক্ত পড়লে, বা জ্বর, ওজন কমা বা শ্বাসকষ্টের সঙ্গে হলে ডাক্তার দেখান, কারণ টিবি পরীক্ষার প্রয়োজন হতে পারে।")},
    {"key": "diarrhoea", "kind": "symptom", "category": "disease", "tags": "diarrhoea,loose motions,ors",
     "en": ("Diarrhoea (loose motions)", "Diarrhoea makes the body lose water. Drink ORS (oral rehydration solution) after every loose stool and keep eating and drinking. Go to a health centre if there is blood in the stool, high fever, signs of dehydration (very dry mouth, little urine, sunken eyes), or if a child or an older person is very weak."),
     "hi": ("दस्त", "दस्त में शरीर से पानी निकल जाता है। हर बार पतला मल आने के बाद ओआरएस (ओरल रीहाइड्रेशन घोल) पिएँ और खाना-पीना जारी रखें। यदि मल में खून हो, तेज़ बुखार हो, पानी की कमी के लक्षण हों (बहुत सूखा मुँह, कम पेशाब, धँसी आँखें), या बच्चा या बुज़ुर्ग बहुत कमज़ोर हो तो स्वास्थ्य केंद्र जाएँ।"),
     "bn": ("ডায়রিয়া", "ডায়রিয়ায় শরীর থেকে পানি বেরিয়ে যায়। প্রতিবার পাতলা পায়খানার পরে ওআরএস (ওরাল রিহাইড্রেশন দ্রবণ) খান এবং খাওয়া-দাওয়া চালিয়ে যান। পায়খানায় রক্ত থাকলে, তীব্র জ্বর হলে, পানিশূন্যতার লক্ষণ (খুব শুকনো মুখ, কম প্রস্রাব, বসে যাওয়া চোখ) দেখা দিলে, বা শিশু বা বয়স্ক ব্যক্তি খুব দুর্বল হলে স্বাস্থ্যকেন্দ্রে যান।")},
    {"key": "handwashing", "kind": "info", "category": "preventive", "tags": "hygiene,prevention,infection",
     "en": ("Wash your hands to stay healthy", "Wash your hands with soap and water for at least 20 seconds before eating or cooking and after using the toilet. This prevents diarrhoea and many other infections."),
     "hi": ("स्वस्थ रहने के लिए हाथ धोएँ", "खाना खाने या बनाने से पहले और शौच के बाद कम से कम 20 सेकंड तक साबुन और पानी से हाथ धोएँ। इससे दस्त और कई संक्रमण रुकते हैं।"),
     "bn": ("সুস্থ থাকতে হাত ধুয়ে নিন", "খাওয়ার বা রান্নার আগে এবং শৌচাগার ব্যবহারের পরে অন্তত ২০ সেকেন্ড সাবান ও জল দিয়ে হাত ধুয়ে নিন। এতে ডায়রিয়া ও অনেক সংক্রমণ রোধ হয়।")},
    {"key": "mosquito", "kind": "info", "category": "preventive", "tags": "dengue,malaria,mosquito,prevention",
     "en": ("Protect yourself from mosquitoes", "Mosquitoes spread dengue and malaria. Do not let water stand in pots, coolers or tyres, sleep under a net, and cover your arms and legs in the evening. Fever with chills or severe body pain needs a test at a health centre."),
     "hi": ("मच्छरों से बचें", "मच्छर डेंगू और मलेरिया फैलाते हैं। बर्तनों, कूलरों और टायरों में पानी जमा न होने दें, मच्छरदानी में सोएँ और शाम को हाथ-पैर ढककर रखें। ठंड के साथ बुखार या तेज़ बदन दर्द हो तो स्वास्थ्य केंद्र पर जाँच कराएँ।"),
     "bn": ("মশা থেকে নিজেকে বাঁচান", "মশা ডেঙ্গু ও ম্যালেরিয়া ছড়ায়। পাত্র, কুলার ও টায়ারে জল জমতে দেবেন না, মশারির নিচে ঘুমান এবং সন্ধ্যায় হাত-পা ঢেকে রাখুন। কাঁপুনি দিয়ে জ্বর বা তীব্র গা-ব্যথা হলে স্বাস্থ্যকেন্দ্রে পরীক্ষা করান।")},
    {"key": "pregnancy", "kind": "info", "category": "maternal", "tags": "pregnancy,maternal,antenatal",
     "en": ("Care during pregnancy", "Visit the health centre for regular check-ups during pregnancy. Take the iron and folic acid tablets as advised, eat a balanced diet, and plan to deliver at a health facility. Go immediately if there is bleeding, severe headache, swelling of the face or hands, or if the baby moves less."),
     "hi": ("गर्भावस्था में देखभाल", "गर्भावस्था में नियमित जाँच के लिए स्वास्थ्य केंद्र जाएँ। सलाह के अनुसार आयरन और फोलिक एसिड की गोलियाँ लें, संतुलित आहार खाएँ और प्रसव स्वास्थ्य केंद्र में कराने की योजना बनाएँ। रक्तस्राव, तेज़ सिरदर्द, चेहरे या हाथों में सूजन हो, या शिशु की हलचल कम लगे तो तुरंत जाएँ।"),
     "bn": ("গর্ভাবস্থায় যত্ন", "গর্ভাবস্থায় নিয়মিত পরীক্ষার জন্য স্বাস্থ্যকেন্দ্রে যান। পরামর্শমতো আয়রন ও ফলিক অ্যাসিড ট্যাবলেট খান, সুষম খাবার খান এবং স্বাস্থ্যকেন্দ্রে প্রসবের পরিকল্পনা করুন। রক্তপাত, তীব্র মাথাব্যথা, মুখ বা হাত ফুলে যাওয়া, বা শিশুর নড়াচড়া কম মনে হলে এখনই যান।")},
]
