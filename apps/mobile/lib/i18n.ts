// The Companion in eight languages (PRD §7.8, §10.1).
//
// The same eight `config.yaml` gives the broadcast generator, in the same
// fixed order, so a person who reads a push notification in Marathi reads the
// screen it deep-links to in Marathi as well.
//
// **These are static UI strings, hand-written, not model output.** The AI
// layer translates *broadcasts* — the words an operator approved for a
// specific crowd at a specific moment (PRD §8.2). It does not translate this
// file, and it must not: an app's own chrome should not vary between builds,
// and a safety instruction that reads differently each time it is generated
// is not one anybody can be trained on.
//
// They should still be reviewed by native speakers before a real deployment.
// Short, plain phrasing is chosen deliberately over idiom — a person reading
// this is in a crowd, on a phone, possibly frightened.
//
// Interpolation is `{n}`, substituted by `t()`. Deliberately not a library:
// one placeholder is the entire requirement, and a formatter that pluralises
// eight languages correctly is a bigger dependency than the problem.

import { getLocales } from "expo-localization";

/** PRD §8.2's language set, sorted, matching `config.yaml`'s `ai.languages`. */
export const LANGUAGES = ["bn", "en", "hi", "kn", "mr", "or", "ta", "te"] as const;
export type Lang = (typeof LANGUAGES)[number];

/** Each language named in itself — the only honest way to render a language
 * switcher for someone who cannot read the current one. */
export const LANGUAGE_NAMES: Record<Lang, string> = {
  bn: "বাংলা",
  en: "English",
  hi: "हिन्दी",
  kn: "ಕನ್ನಡ",
  mr: "मराठी",
  or: "ଓଡ଼ିଆ",
  ta: "தமிழ்",
  te: "తెలుగు",
};

const en = {
  "common.offline": "Offline",
  "common.updated": "Updated {n}",
  "common.justNow": "just now",
  "common.minAgo": "{n} min ago",
  "common.hoursAgo": "{n} h ago",
  "common.retry": "Retry",
  "common.settings": "Settings",
  "common.language": "Language",
  "common.role": "Role",
  "common.people": "{n} people",

  "consent.title": "CrowdShield keeps you safe without knowing who you are.",
  "consent.body":
    "We record which area of the venue you are in — never your exact location, never your identity. Your phone works out its own area and sends only that. You can turn this off at any time and still receive safety alerts.",
  "consent.contribute": "Contribute anonymous safety data",
  "consent.alertsOnly": "Alerts only",

  "role.visitor": "Visitor",
  "role.marshal": "Marshal",

  "tab.home": "Home",
  "tab.map": "Map",
  "tab.route": "Route",
  "tab.alerts": "Alerts",
  "tab.report": "Report",
  "tab.tasks": "Tasks",
  "tab.brief": "Brief",
  "tab.roster": "Roster",

  "level.green": "Comfortable",
  "level.amber": "Busy",
  "level.orange": "Very crowded",
  "level.red": "Dangerous",
  "level.critical": "Critical",

  "home.yourZone": "You are in",
  "home.locating": "Finding your area…",
  "home.outside": "You are not inside the venue",
  "home.wait": "About {n} min wait",
  "home.safeExit": "Safest way out",

  "route.nearestExit": "Nearest safe exit",
  "route.why": "Why this way",
  "route.same": "This is also the shortest way.",
  "route.none": "No route available right now.",
  "route.unchecked": "Cannot check the safest way out right now.",
  "route.cached": "Saved route — the venue may have changed.",

  "alerts.none": "No alerts near you.",

  "report.title": "Report something",
  "report.category": "What is happening?",
  "report.describe": "Add a detail (optional)",
  "report.photo": "Add photo",
  "report.send": "Send report",
  "report.sent": "Sent. Thank you.",
  "report.queued": "Saved. It will send when you are back online.",

  "cat.crowd_surge": "Crowd surge",
  "cat.medical": "Medical",
  "cat.barricade": "Barricade",
  "cat.lost_person": "Lost person",
  "cat.other": "Other",

  "task.none": "No tasks assigned.",
  "task.accept": "Accept",
  "task.enRoute": "En route",
  "task.onSite": "On site",
  "task.complete": "Complete",

  "brief.upstream": "{n} people will reach you",
  "brief.eta": "in {n} min",
  "brief.nothing": "Nothing heading toward you right now.",

  "roster.none": "No other marshals reporting in.",
  "roster.gaps": "No marshal here",

  "privacy.title": "What this app collects",
  "privacy.body":
    "Your phone works out which area of the venue it is in and sends only that area, how you are moving, and a code that changes every 15 minutes. Not your name, not your number, not your exact position. Nothing is kept after the event.",
  "privacy.contributing": "Contributing anonymous safety data",
  "privacy.alertsOnlyMode": "Alerts only — not contributing",
  "privacy.forget": "Delete everything on this phone",
  "privacy.forgotten": "Deleted.",

  "notify.title": "Crowding near you",
  "notify.body": "{n} is getting dangerous. Tap for the safest way out.",
} as const;

export type StringKey = keyof typeof en;

const hi: Record<StringKey, string> = {
  "common.offline": "ऑफ़लाइन",
  "common.updated": "{n} अपडेट हुआ",
  "common.justNow": "अभी",
  "common.minAgo": "{n} मिनट पहले",
  "common.hoursAgo": "{n} घंटे पहले",
  "common.retry": "फिर कोशिश करें",
  "common.settings": "सेटिंग्स",
  "common.language": "भाषा",
  "common.role": "भूमिका",
  "common.people": "{n} लोग",

  "consent.title": "क्राउडशील्ड आपकी पहचान जाने बिना आपकी सुरक्षा करता है।",
  "consent.body":
    "हम केवल यह दर्ज करते हैं कि आप परिसर के किस क्षेत्र में हैं — कभी आपका सटीक स्थान नहीं, कभी आपकी पहचान नहीं। आपका फ़ोन स्वयं अपना क्षेत्र तय करता है और केवल वही भेजता है। आप इसे कभी भी बंद कर सकते हैं और फिर भी सुरक्षा चेतावनियाँ पाते रहेंगे।",
  "consent.contribute": "गुमनाम सुरक्षा डेटा दें",
  "consent.alertsOnly": "केवल चेतावनियाँ",

  "role.visitor": "दर्शनार्थी",
  "role.marshal": "मार्शल",

  "tab.home": "होम",
  "tab.map": "नक्शा",
  "tab.route": "रास्ता",
  "tab.alerts": "चेतावनियाँ",
  "tab.report": "सूचना दें",
  "tab.tasks": "कार्य",
  "tab.brief": "ब्रीफ़",
  "tab.roster": "टीम",

  "level.green": "आरामदायक",
  "level.amber": "भीड़भाड़",
  "level.orange": "बहुत भीड़",
  "level.red": "खतरनाक",
  "level.critical": "अति गंभीर",

  "home.yourZone": "आप यहाँ हैं",
  "home.locating": "आपका क्षेत्र पता किया जा रहा है…",
  "home.outside": "आप परिसर के भीतर नहीं हैं",
  "home.wait": "लगभग {n} मिनट प्रतीक्षा",
  "home.safeExit": "बाहर जाने का सुरक्षित रास्ता",

  "route.nearestExit": "निकटतम सुरक्षित निकास",
  "route.why": "यह रास्ता क्यों",
  "route.same": "यही सबसे छोटा रास्ता भी है।",
  "route.none": "अभी कोई रास्ता उपलब्ध नहीं है।",
  "route.unchecked": "अभी सबसे सुरक्षित रास्ता जांचा नहीं जा सकता।",
  "route.cached": "सहेजा गया रास्ता — परिसर की स्थिति बदल सकती है।",

  "alerts.none": "आपके पास कोई चेतावनी नहीं है।",

  "report.title": "कुछ बताएं",
  "report.category": "क्या हो रहा है?",
  "report.describe": "कुछ और बताएं (वैकल्पिक)",
  "report.photo": "फ़ोटो जोड़ें",
  "report.send": "सूचना भेजें",
  "report.sent": "भेज दिया गया। धन्यवाद।",
  "report.queued": "सहेजा गया। नेटवर्क आते ही भेज दिया जाएगा।",

  "cat.crowd_surge": "भीड़ का दबाव",
  "cat.medical": "चिकित्सा",
  "cat.barricade": "बैरिकेड",
  "cat.lost_person": "बिछड़ा व्यक्ति",
  "cat.other": "अन्य",

  "task.none": "कोई कार्य नहीं सौंपा गया।",
  "task.accept": "स्वीकार करें",
  "task.enRoute": "रास्ते में",
  "task.onSite": "पहुँच गए",
  "task.complete": "पूरा हुआ",

  "brief.upstream": "{n} लोग आप तक पहुँचेंगे",
  "brief.eta": "{n} मिनट में",
  "brief.nothing": "अभी आपकी ओर कोई नहीं आ रहा।",

  "roster.none": "कोई अन्य मार्शल रिपोर्ट नहीं कर रहा।",
  "roster.gaps": "यहाँ कोई मार्शल नहीं",

  "privacy.title": "यह ऐप क्या इकट्ठा करता है",
  "privacy.body":
    "आपका फ़ोन तय करता है कि वह परिसर के किस क्षेत्र में है और केवल वही क्षेत्र, आपकी चाल, और हर 15 मिनट में बदलने वाला एक कोड भेजता है। न आपका नाम, न नंबर, न आपकी सटीक जगह। आयोजन के बाद कुछ भी नहीं रखा जाता।",
  "privacy.contributing": "गुमनाम सुरक्षा डेटा दे रहे हैं",
  "privacy.alertsOnlyMode": "केवल चेतावनियाँ — डेटा नहीं दे रहे",
  "privacy.forget": "इस फ़ोन से सब कुछ मिटाएँ",
  "privacy.forgotten": "मिटा दिया गया।",

  "notify.title": "आपके पास भीड़ बढ़ रही है",
  "notify.body": "{n} खतरनाक हो रहा है। सुरक्षित रास्ते के लिए टैप करें।",
};

const bn: Record<StringKey, string> = {
  "common.offline": "অফলাইন",
  "common.updated": "{n} আপডেট হয়েছে",
  "common.justNow": "এইমাত্র",
  "common.minAgo": "{n} মিনিট আগে",
  "common.hoursAgo": "{n} ঘণ্টা আগে",
  "common.retry": "আবার চেষ্টা করুন",
  "common.settings": "সেটিংস",
  "common.language": "ভাষা",
  "common.role": "ভূমিকা",
  "common.people": "{n} জন",

  "consent.title": "ক্রাউডশিল্ড আপনি কে তা না জেনেই আপনাকে নিরাপদ রাখে।",
  "consent.body":
    "আমরা শুধু নথিভুক্ত করি আপনি প্রাঙ্গণের কোন এলাকায় আছেন — কখনও আপনার সঠিক অবস্থান নয়, কখনও আপনার পরিচয় নয়। আপনার ফোন নিজেই তার এলাকা নির্ণয় করে এবং শুধু সেটুকুই পাঠায়। আপনি যেকোনো সময় এটি বন্ধ করতে পারেন এবং তবুও নিরাপত্তা সতর্কতা পাবেন।",
  "consent.contribute": "নাম গোপন রেখে নিরাপত্তা তথ্য দিন",
  "consent.alertsOnly": "শুধু সতর্কতা",

  "role.visitor": "দর্শনার্থী",
  "role.marshal": "মার্শাল",

  "tab.home": "হোম",
  "tab.map": "মানচিত্র",
  "tab.route": "পথ",
  "tab.alerts": "সতর্কতা",
  "tab.report": "জানান",
  "tab.tasks": "কাজ",
  "tab.brief": "ব্রিফ",
  "tab.roster": "দল",

  "level.green": "স্বচ্ছন্দ",
  "level.amber": "ভিড়",
  "level.orange": "অত্যধিক ভিড়",
  "level.red": "বিপজ্জনক",
  "level.critical": "সংকটজনক",

  "home.yourZone": "আপনি আছেন",
  "home.locating": "আপনার এলাকা খোঁজা হচ্ছে…",
  "home.outside": "আপনি প্রাঙ্গণের ভিতরে নেই",
  "home.wait": "প্রায় {n} মিনিট অপেক্ষা",
  "home.safeExit": "বেরোনোর নিরাপদ পথ",

  "route.nearestExit": "নিকটতম নিরাপদ প্রস্থান",
  "route.why": "কেন এই পথ",
  "route.same": "এটিই সবচেয়ে সংক্ষিপ্ত পথও।",
  "route.none": "এখন কোনো পথ পাওয়া যাচ্ছে না।",
  "route.unchecked": "এখন নিরাপদতম পথ যাচাই করা যাচ্ছে না।",
  "route.cached": "সংরক্ষিত পথ — পরিস্থিতি বদলে থাকতে পারে।",

  "alerts.none": "আপনার কাছে কোনো সতর্কতা নেই।",

  "report.title": "কিছু জানান",
  "report.category": "কী ঘটছে?",
  "report.describe": "আরও কিছু লিখুন (ঐচ্ছিক)",
  "report.photo": "ছবি যোগ করুন",
  "report.send": "পাঠান",
  "report.sent": "পাঠানো হয়েছে। ধন্যবাদ।",
  "report.queued": "সংরক্ষিত। নেটওয়ার্ক এলে পাঠানো হবে।",

  "cat.crowd_surge": "ভিড়ের চাপ",
  "cat.medical": "চিকিৎসা",
  "cat.barricade": "ব্যারিকেড",
  "cat.lost_person": "হারিয়ে যাওয়া ব্যক্তি",
  "cat.other": "অন্যান্য",

  "task.none": "কোনো কাজ দেওয়া হয়নি।",
  "task.accept": "গ্রহণ করুন",
  "task.enRoute": "পথে আছি",
  "task.onSite": "পৌঁছেছি",
  "task.complete": "সম্পন্ন",

  "brief.upstream": "{n} জন আপনার কাছে পৌঁছাবে",
  "brief.eta": "{n} মিনিটে",
  "brief.nothing": "এখন আপনার দিকে কেউ আসছে না।",

  "roster.none": "অন্য কোনো মার্শাল রিপোর্ট করছেন না।",
  "roster.gaps": "এখানে কোনো মার্শাল নেই",

  "privacy.title": "এই অ্যাপ কী সংগ্রহ করে",
  "privacy.body":
    "আপনার ফোন নির্ণয় করে সে প্রাঙ্গণের কোন এলাকায় আছে এবং শুধু সেই এলাকা, আপনি কীভাবে চলছেন, আর প্রতি ১৫ মিনিটে বদলে যাওয়া একটি কোড পাঠায়। আপনার নাম নয়, নম্বর নয়, সঠিক অবস্থান নয়। অনুষ্ঠানের পরে কিছুই রাখা হয় না।",
  "privacy.contributing": "নাম গোপন রেখে তথ্য দিচ্ছেন",
  "privacy.alertsOnlyMode": "শুধু সতর্কতা — তথ্য দিচ্ছেন না",
  "privacy.forget": "এই ফোন থেকে সব মুছুন",
  "privacy.forgotten": "মুছে ফেলা হয়েছে।",

  "notify.title": "আপনার কাছে ভিড় বাড়ছে",
  "notify.body": "{n} বিপজ্জনক হয়ে উঠছে। নিরাপদ পথের জন্য ট্যাপ করুন।",
};

const mr: Record<StringKey, string> = {
  "common.offline": "ऑफलाइन",
  "common.updated": "{n} अद्ययावत",
  "common.justNow": "आत्ताच",
  "common.minAgo": "{n} मिनिटांपूर्वी",
  "common.hoursAgo": "{n} तासांपूर्वी",
  "common.retry": "पुन्हा प्रयत्न करा",
  "common.settings": "सेटिंग्ज",
  "common.language": "भाषा",
  "common.role": "भूमिका",
  "common.people": "{n} लोक",

  "consent.title": "क्राउडशील्ड तुमची ओळख न घेता तुम्हाला सुरक्षित ठेवते.",
  "consent.body":
    "तुम्ही परिसराच्या कोणत्या भागात आहात एवढेच आम्ही नोंदवतो — तुमचे नेमके ठिकाण कधीच नाही, तुमची ओळख कधीच नाही. तुमचा फोन स्वतःच त्याचा भाग ठरवतो आणि तेवढेच पाठवतो. तुम्ही हे कधीही बंद करू शकता आणि तरीही सुरक्षा सूचना मिळत राहतील.",
  "consent.contribute": "निनावी सुरक्षा माहिती द्या",
  "consent.alertsOnly": "फक्त सूचना",

  "role.visitor": "भाविक",
  "role.marshal": "मार्शल",

  "tab.home": "मुख्यपृष्ठ",
  "tab.map": "नकाशा",
  "tab.route": "मार्ग",
  "tab.alerts": "सूचना",
  "tab.report": "कळवा",
  "tab.tasks": "कामे",
  "tab.brief": "माहिती",
  "tab.roster": "संघ",

  "level.green": "आरामदायी",
  "level.amber": "गर्दी",
  "level.orange": "खूप गर्दी",
  "level.red": "धोकादायक",
  "level.critical": "अत्यंत गंभीर",

  "home.yourZone": "तुम्ही येथे आहात",
  "home.locating": "तुमचा भाग शोधत आहे…",
  "home.outside": "तुम्ही परिसरात नाही",
  "home.wait": "अंदाजे {n} मिनिटे प्रतीक्षा",
  "home.safeExit": "बाहेर जाण्याचा सुरक्षित मार्ग",

  "route.nearestExit": "जवळचे सुरक्षित निर्गमन",
  "route.why": "हा मार्ग का",
  "route.same": "हाच सर्वात जवळचा मार्गही आहे.",
  "route.none": "सध्या कोणताही मार्ग उपलब्ध नाही.",
  "route.unchecked": "सध्या सर्वात सुरक्षित मार्ग तपासता येत नाही.",
  "route.cached": "जतन केलेला मार्ग — परिस्थिती बदललेली असू शकते.",

  "alerts.none": "तुमच्या जवळ कोणतीही सूचना नाही.",

  "report.title": "काहीतरी कळवा",
  "report.category": "काय घडत आहे?",
  "report.describe": "अधिक माहिती द्या (ऐच्छिक)",
  "report.photo": "फोटो जोडा",
  "report.send": "पाठवा",
  "report.sent": "पाठवले. धन्यवाद.",
  "report.queued": "जतन केले. नेटवर्क आल्यावर पाठवले जाईल.",

  "cat.crowd_surge": "गर्दीचा दाब",
  "cat.medical": "वैद्यकीय",
  "cat.barricade": "बॅरिकेड",
  "cat.lost_person": "हरवलेली व्यक्ती",
  "cat.other": "इतर",

  "task.none": "कोणतेही काम दिलेले नाही.",
  "task.accept": "स्वीकारा",
  "task.enRoute": "मार्गावर",
  "task.onSite": "पोहोचलो",
  "task.complete": "पूर्ण",

  "brief.upstream": "{n} लोक तुमच्यापर्यंत पोहोचतील",
  "brief.eta": "{n} मिनिटांत",
  "brief.nothing": "सध्या तुमच्या दिशेने कोणी येत नाही.",

  "roster.none": "इतर कोणताही मार्शल नोंदवत नाही.",
  "roster.gaps": "इथे कोणी मार्शल नाही",

  "privacy.title": "हे अ‍ॅप काय गोळा करते",
  "privacy.body":
    "तुमचा फोन तो परिसराच्या कोणत्या भागात आहे हे ठरवतो आणि फक्त तोच भाग, तुमची हालचाल, आणि दर 15 मिनिटांनी बदलणारा एक कोड पाठवतो. तुमचे नाव नाही, क्रमांक नाही, नेमके ठिकाण नाही. कार्यक्रमानंतर काहीही ठेवले जात नाही.",
  "privacy.contributing": "निनावी सुरक्षा माहिती देत आहात",
  "privacy.alertsOnlyMode": "फक्त सूचना — माहिती देत नाही",
  "privacy.forget": "या फोनवरील सर्व काही हटवा",
  "privacy.forgotten": "हटवले.",

  "notify.title": "तुमच्या जवळ गर्दी वाढत आहे",
  "notify.body": "{n} धोकादायक होत आहे. सुरक्षित मार्गासाठी टॅप करा.",
};

const ta: Record<StringKey, string> = {
  "common.offline": "இணையம் இல்லை",
  "common.updated": "{n} புதுப்பிக்கப்பட்டது",
  "common.justNow": "இப்போதுதான்",
  "common.minAgo": "{n} நிமிடங்களுக்கு முன்",
  "common.hoursAgo": "{n} மணி நேரத்திற்கு முன்",
  "common.retry": "மீண்டும் முயற்சிக்கவும்",
  "common.settings": "அமைப்புகள்",
  "common.language": "மொழி",
  "common.role": "பங்கு",
  "common.people": "{n} பேர்",

  "consent.title": "க்ரவுட்ஷீல்ட் நீங்கள் யார் என்று தெரியாமலேயே உங்களைப் பாதுகாக்கிறது.",
  "consent.body":
    "நீங்கள் வளாகத்தின் எந்தப் பகுதியில் இருக்கிறீர்கள் என்பதை மட்டுமே நாங்கள் பதிவு செய்கிறோம் — உங்கள் சரியான இடத்தை ஒருபோதும் இல்லை, உங்கள் அடையாளத்தை ஒருபோதும் இல்லை. உங்கள் தொலைபேசி தானே அதன் பகுதியைக் கணக்கிட்டு அதை மட்டும் அனுப்புகிறது. நீங்கள் எப்போது வேண்டுமானாலும் இதை நிறுத்தலாம், பாதுகாப்பு எச்சரிக்கைகள் தொடர்ந்து வரும்.",
  "consent.contribute": "பெயர் இல்லாத பாதுகாப்புத் தகவலை வழங்கவும்",
  "consent.alertsOnly": "எச்சரிக்கைகள் மட்டும்",

  "role.visitor": "பக்தர்",
  "role.marshal": "மார்ஷல்",

  "tab.home": "முகப்பு",
  "tab.map": "வரைபடம்",
  "tab.route": "வழி",
  "tab.alerts": "எச்சரிக்கை",
  "tab.report": "தெரிவிக்க",
  "tab.tasks": "பணிகள்",
  "tab.brief": "விவரம்",
  "tab.roster": "குழு",

  "level.green": "வசதியானது",
  "level.amber": "கூட்டம்",
  "level.orange": "மிகுந்த கூட்டம்",
  "level.red": "ஆபத்தானது",
  "level.critical": "மிக ஆபத்தானது",

  "home.yourZone": "நீங்கள் இருப்பது",
  "home.locating": "உங்கள் பகுதி கண்டறியப்படுகிறது…",
  "home.outside": "நீங்கள் வளாகத்திற்குள் இல்லை",
  "home.wait": "சுமார் {n} நிமிட காத்திருப்பு",
  "home.safeExit": "வெளியேறும் பாதுகாப்பான வழி",

  "route.nearestExit": "அருகிலுள்ள பாதுகாப்பான வெளியேற்றம்",
  "route.why": "ஏன் இந்த வழி",
  "route.same": "இதுவே குறுகிய வழியும் ஆகும்.",
  "route.none": "இப்போது வழி எதுவும் இல்லை.",
  "route.unchecked": "பாதுகாப்பான வழியை இப்போது சரிபார்க்க முடியவில்லை.",
  "route.cached": "சேமித்த வழி — நிலைமை மாறியிருக்கலாம்.",

  "alerts.none": "உங்கள் அருகில் எச்சரிக்கை இல்லை.",

  "report.title": "ஏதாவது தெரிவிக்கவும்",
  "report.category": "என்ன நடக்கிறது?",
  "report.describe": "மேலும் விவரம் (விருப்பம்)",
  "report.photo": "படம் சேர்க்க",
  "report.send": "அனுப்பு",
  "report.sent": "அனுப்பப்பட்டது. நன்றி.",
  "report.queued": "சேமிக்கப்பட்டது. இணையம் வந்ததும் அனுப்பப்படும்.",

  "cat.crowd_surge": "கூட்ட நெரிசல்",
  "cat.medical": "மருத்துவம்",
  "cat.barricade": "தடுப்பு",
  "cat.lost_person": "காணாமல் போனவர்",
  "cat.other": "மற்றவை",

  "task.none": "பணி எதுவும் ஒதுக்கப்படவில்லை.",
  "task.accept": "ஏற்கிறேன்",
  "task.enRoute": "வழியில்",
  "task.onSite": "இடத்தில்",
  "task.complete": "முடிந்தது",

  "brief.upstream": "{n} பேர் உங்களை அடைவார்கள்",
  "brief.eta": "{n} நிமிடத்தில்",
  "brief.nothing": "இப்போது உங்கள் பக்கம் யாரும் வரவில்லை.",

  "roster.none": "வேறு மார்ஷல் யாரும் தெரிவிக்கவில்லை.",
  "roster.gaps": "இங்கு மார்ஷல் இல்லை",

  "privacy.title": "இந்த செயலி என்ன சேகரிக்கிறது",
  "privacy.body":
    "உங்கள் தொலைபேசி வளாகத்தின் எந்தப் பகுதியில் உள்ளது என்பதைக் கணக்கிட்டு, அந்தப் பகுதியையும், நீங்கள் நகரும் விதத்தையும், ஒவ்வொரு 15 நிமிடத்திற்கும் மாறும் ஒரு குறியீட்டையும் மட்டுமே அனுப்புகிறது. உங்கள் பெயர் இல்லை, எண் இல்லை, சரியான இடம் இல்லை. நிகழ்வுக்குப் பிறகு எதுவும் வைக்கப்படுவதில்லை.",
  "privacy.contributing": "பெயர் இல்லாத தகவலை வழங்குகிறீர்கள்",
  "privacy.alertsOnlyMode": "எச்சரிக்கைகள் மட்டும் — தகவல் வழங்கவில்லை",
  "privacy.forget": "இந்த தொலைபேசியில் உள்ள அனைத்தையும் நீக்கு",
  "privacy.forgotten": "நீக்கப்பட்டது.",

  "notify.title": "உங்கள் அருகில் கூட்டம் அதிகரிக்கிறது",
  "notify.body": "{n} ஆபத்தானதாக மாறுகிறது. பாதுகாப்பான வழிக்குத் தட்டவும்.",
};

const te: Record<StringKey, string> = {
  "common.offline": "ఆఫ్‌లైన్",
  "common.updated": "{n} నవీకరించబడింది",
  "common.justNow": "ఇప్పుడే",
  "common.minAgo": "{n} నిమిషాల క్రితం",
  "common.hoursAgo": "{n} గంటల క్రితం",
  "common.retry": "మళ్ళీ ప్రయత్నించండి",
  "common.settings": "సెట్టింగ్‌లు",
  "common.language": "భాష",
  "common.role": "పాత్ర",
  "common.people": "{n} మంది",

  "consent.title": "క్రౌడ్‌షీల్డ్ మీరు ఎవరో తెలియకుండానే మిమ్మల్ని సురక్షితంగా ఉంచుతుంది.",
  "consent.body":
    "మీరు ప్రాంగణంలోని ఏ ప్రాంతంలో ఉన్నారో మాత్రమే మేము నమోదు చేస్తాము — మీ ఖచ్చితమైన స్థానం ఎప్పుడూ కాదు, మీ గుర్తింపు ఎప్పుడూ కాదు. మీ ఫోన్ దాని ప్రాంతాన్ని తానే గుర్తించి దాన్ని మాత్రమే పంపుతుంది. మీరు దీన్ని ఎప్పుడైనా ఆపవచ్చు, అప్పుడూ భద్రతా హెచ్చరికలు అందుతాయి.",
  "consent.contribute": "పేరు లేకుండా భద్రతా సమాచారం ఇవ్వండి",
  "consent.alertsOnly": "హెచ్చరికలు మాత్రమే",

  "role.visitor": "భక్తుడు",
  "role.marshal": "మార్షల్",

  "tab.home": "హోమ్",
  "tab.map": "పటం",
  "tab.route": "దారి",
  "tab.alerts": "హెచ్చరికలు",
  "tab.report": "తెలియజేయండి",
  "tab.tasks": "పనులు",
  "tab.brief": "వివరం",
  "tab.roster": "బృందం",

  "level.green": "సౌకర్యంగా",
  "level.amber": "రద్దీ",
  "level.orange": "చాలా రద్దీ",
  "level.red": "ప్రమాదకరం",
  "level.critical": "అత్యంత ప్రమాదకరం",

  "home.yourZone": "మీరు ఇక్కడ ఉన్నారు",
  "home.locating": "మీ ప్రాంతాన్ని కనుగొంటున్నాము…",
  "home.outside": "మీరు ప్రాంగణం లోపల లేరు",
  "home.wait": "సుమారు {n} నిమిషాల నిరీక్షణ",
  "home.safeExit": "బయటకు వెళ్ళే సురక్షిత దారి",

  "route.nearestExit": "సమీప సురక్షిత నిష్క్రమణ",
  "route.why": "ఈ దారి ఎందుకు",
  "route.same": "ఇదే అతి దగ్గరి దారి కూడా.",
  "route.none": "ప్రస్తుతం దారి అందుబాటులో లేదు.",
  "route.unchecked": "ఇప్పుడు సురక్షితమైన మార్గాన్ని తనిఖీ చేయలేము.",
  "route.cached": "సేవ్ చేసిన దారి — పరిస్థితి మారి ఉండవచ్చు.",

  "alerts.none": "మీ దగ్గర హెచ్చరికలు లేవు.",

  "report.title": "ఏదైనా తెలియజేయండి",
  "report.category": "ఏమి జరుగుతోంది?",
  "report.describe": "మరింత వివరం (ఐచ్ఛికం)",
  "report.photo": "ఫోటో జోడించండి",
  "report.send": "పంపండి",
  "report.sent": "పంపబడింది. ధన్యవాదాలు.",
  "report.queued": "సేవ్ అయింది. నెట్‌వర్క్ వచ్చాక పంపబడుతుంది.",

  "cat.crowd_surge": "రద్దీ ఒత్తిడి",
  "cat.medical": "వైద్యం",
  "cat.barricade": "బారికేడ్",
  "cat.lost_person": "తప్పిపోయిన వ్యక్తి",
  "cat.other": "ఇతరం",

  "task.none": "ఏ పని కేటాయించలేదు.",
  "task.accept": "అంగీకరిస్తున్నాను",
  "task.enRoute": "దారిలో",
  "task.onSite": "చేరుకున్నాను",
  "task.complete": "పూర్తయింది",

  "brief.upstream": "{n} మంది మీ వద్దకు చేరుకుంటారు",
  "brief.eta": "{n} నిమిషాల్లో",
  "brief.nothing": "ప్రస్తుతం మీ వైపు ఎవరూ రావడం లేదు.",

  "roster.none": "మరే మార్షల్ నివేదించడం లేదు.",
  "roster.gaps": "ఇక్కడ మార్షల్ లేరు",

  "privacy.title": "ఈ యాప్ ఏమి సేకరిస్తుంది",
  "privacy.body":
    "మీ ఫోన్ ప్రాంగణంలోని ఏ ప్రాంతంలో ఉందో గుర్తించి, ఆ ప్రాంతాన్ని, మీరు ఎలా కదులుతున్నారో, ప్రతి 15 నిమిషాలకు మారే ఒక కోడ్‌ను మాత్రమే పంపుతుంది. మీ పేరు కాదు, నంబర్ కాదు, ఖచ్చితమైన స్థానం కాదు. కార్యక్రమం తర్వాత ఏదీ ఉంచబడదు.",
  "privacy.contributing": "పేరు లేకుండా సమాచారం ఇస్తున్నారు",
  "privacy.alertsOnlyMode": "హెచ్చరికలు మాత్రమే — సమాచారం ఇవ్వడం లేదు",
  "privacy.forget": "ఈ ఫోన్‌లోని అంతా తొలగించండి",
  "privacy.forgotten": "తొలగించబడింది.",

  "notify.title": "మీ దగ్గర రద్దీ పెరుగుతోంది",
  "notify.body": "{n} ప్రమాదకరంగా మారుతోంది. సురక్షిత దారి కోసం నొక్కండి.",
};

const kn: Record<StringKey, string> = {
  "common.offline": "ಆಫ್‌ಲೈನ್",
  "common.updated": "{n} ನವೀಕರಿಸಲಾಗಿದೆ",
  "common.justNow": "ಈಗಷ್ಟೇ",
  "common.minAgo": "{n} ನಿಮಿಷಗಳ ಹಿಂದೆ",
  "common.hoursAgo": "{n} ಗಂಟೆಗಳ ಹಿಂದೆ",
  "common.retry": "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ",
  "common.settings": "ಸಂಯೋಜನೆಗಳು",
  "common.language": "ಭಾಷೆ",
  "common.role": "ಪಾತ್ರ",
  "common.people": "{n} ಜನ",

  "consent.title": "ಕ್ರೌಡ್‌ಶೀಲ್ಡ್ ನೀವು ಯಾರೆಂದು ತಿಳಿಯದೆಯೇ ನಿಮ್ಮನ್ನು ಸುರಕ್ಷಿತವಾಗಿಡುತ್ತದೆ.",
  "consent.body":
    "ನೀವು ಆವರಣದ ಯಾವ ಪ್ರದೇಶದಲ್ಲಿದ್ದೀರಿ ಎಂಬುದನ್ನು ಮಾತ್ರ ನಾವು ದಾಖಲಿಸುತ್ತೇವೆ — ನಿಮ್ಮ ನಿಖರ ಸ್ಥಳವನ್ನು ಎಂದಿಗೂ ಅಲ್ಲ, ನಿಮ್ಮ ಗುರುತನ್ನು ಎಂದಿಗೂ ಅಲ್ಲ. ನಿಮ್ಮ ಫೋನ್ ತಾನೇ ತನ್ನ ಪ್ರದೇಶವನ್ನು ಕಂಡುಕೊಂಡು ಅಷ್ಟನ್ನೇ ಕಳುಹಿಸುತ್ತದೆ. ನೀವು ಇದನ್ನು ಯಾವಾಗ ಬೇಕಾದರೂ ನಿಲ್ಲಿಸಬಹುದು, ಆಗಲೂ ಸುರಕ್ಷತಾ ಎಚ್ಚರಿಕೆಗಳು ಬರುತ್ತವೆ.",
  "consent.contribute": "ಹೆಸರಿಲ್ಲದೆ ಸುರಕ್ಷತಾ ಮಾಹಿತಿ ನೀಡಿ",
  "consent.alertsOnly": "ಎಚ್ಚರಿಕೆಗಳು ಮಾತ್ರ",

  "role.visitor": "ಭಕ್ತರು",
  "role.marshal": "ಮಾರ್ಷಲ್",

  "tab.home": "ಮುಖಪುಟ",
  "tab.map": "ನಕ್ಷೆ",
  "tab.route": "ದಾರಿ",
  "tab.alerts": "ಎಚ್ಚರಿಕೆ",
  "tab.report": "ತಿಳಿಸಿ",
  "tab.tasks": "ಕಾರ್ಯಗಳು",
  "tab.brief": "ವಿವರ",
  "tab.roster": "ತಂಡ",

  "level.green": "ಆರಾಮದಾಯಕ",
  "level.amber": "ಜನಸಂದಣಿ",
  "level.orange": "ಬಹಳ ಜನಸಂದಣಿ",
  "level.red": "ಅಪಾಯಕಾರಿ",
  "level.critical": "ಅತ್ಯಂತ ಅಪಾಯಕಾರಿ",

  "home.yourZone": "ನೀವು ಇಲ್ಲಿದ್ದೀರಿ",
  "home.locating": "ನಿಮ್ಮ ಪ್ರದೇಶವನ್ನು ಹುಡುಕಲಾಗುತ್ತಿದೆ…",
  "home.outside": "ನೀವು ಆವರಣದ ಒಳಗಿಲ್ಲ",
  "home.wait": "ಸುಮಾರು {n} ನಿಮಿಷ ಕಾಯುವಿಕೆ",
  "home.safeExit": "ಹೊರಹೋಗುವ ಸುರಕ್ಷಿತ ದಾರಿ",

  "route.nearestExit": "ಹತ್ತಿರದ ಸುರಕ್ಷಿತ ನಿರ್ಗಮನ",
  "route.why": "ಈ ದಾರಿ ಏಕೆ",
  "route.same": "ಇದೇ ಅತಿ ಹತ್ತಿರದ ದಾರಿಯೂ ಆಗಿದೆ.",
  "route.none": "ಈಗ ಯಾವ ದಾರಿಯೂ ಲಭ್ಯವಿಲ್ಲ.",
  "route.unchecked": "ಈಗ ಸುರಕ್ಷಿತ ಮಾರ್ಗವನ್ನು ಪರಿಶೀಲಿಸಲು ಆಗುತ್ತಿಲ್ಲ.",
  "route.cached": "ಉಳಿಸಿದ ದಾರಿ — ಪರಿಸ್ಥಿತಿ ಬದಲಾಗಿರಬಹುದು.",

  "alerts.none": "ನಿಮ್ಮ ಹತ್ತಿರ ಯಾವ ಎಚ್ಚರಿಕೆಯೂ ಇಲ್ಲ.",

  "report.title": "ಏನಾದರೂ ತಿಳಿಸಿ",
  "report.category": "ಏನು ನಡೆಯುತ್ತಿದೆ?",
  "report.describe": "ಹೆಚ್ಚಿನ ವಿವರ (ಐಚ್ಛಿಕ)",
  "report.photo": "ಫೋಟೋ ಸೇರಿಸಿ",
  "report.send": "ಕಳುಹಿಸಿ",
  "report.sent": "ಕಳುಹಿಸಲಾಗಿದೆ. ಧನ್ಯವಾದಗಳು.",
  "report.queued": "ಉಳಿಸಲಾಗಿದೆ. ನೆಟ್‌ವರ್ಕ್ ಬಂದಾಗ ಕಳುಹಿಸಲಾಗುತ್ತದೆ.",

  "cat.crowd_surge": "ಜನಸಂದಣಿ ಒತ್ತಡ",
  "cat.medical": "ವೈದ್ಯಕೀಯ",
  "cat.barricade": "ತಡೆಬೇಲಿ",
  "cat.lost_person": "ಕಳೆದುಹೋದ ವ್ಯಕ್ತಿ",
  "cat.other": "ಇತರೆ",

  "task.none": "ಯಾವ ಕಾರ್ಯವನ್ನೂ ನಿಯೋಜಿಸಿಲ್ಲ.",
  "task.accept": "ಸ್ವೀಕರಿಸು",
  "task.enRoute": "ದಾರಿಯಲ್ಲಿ",
  "task.onSite": "ತಲುಪಿದೆ",
  "task.complete": "ಪೂರ್ಣಗೊಂಡಿದೆ",

  "brief.upstream": "{n} ಜನ ನಿಮ್ಮನ್ನು ತಲುಪಲಿದ್ದಾರೆ",
  "brief.eta": "{n} ನಿಮಿಷದಲ್ಲಿ",
  "brief.nothing": "ಈಗ ನಿಮ್ಮ ಕಡೆಗೆ ಯಾರೂ ಬರುತ್ತಿಲ್ಲ.",

  "roster.none": "ಬೇರೆ ಯಾವ ಮಾರ್ಷಲ್ ವರದಿ ಮಾಡುತ್ತಿಲ್ಲ.",
  "roster.gaps": "ಇಲ್ಲಿ ಮಾರ್ಷಲ್ ಇಲ್ಲ",

  "privacy.title": "ಈ ಆ್ಯಪ್ ಏನನ್ನು ಸಂಗ್ರಹಿಸುತ್ತದೆ",
  "privacy.body":
    "ನಿಮ್ಮ ಫೋನ್ ಆವರಣದ ಯಾವ ಪ್ರದೇಶದಲ್ಲಿದೆ ಎಂದು ಕಂಡುಕೊಂಡು, ಆ ಪ್ರದೇಶ, ನೀವು ಹೇಗೆ ಚಲಿಸುತ್ತಿದ್ದೀರಿ, ಮತ್ತು ಪ್ರತಿ 15 ನಿಮಿಷಕ್ಕೆ ಬದಲಾಗುವ ಒಂದು ಸಂಕೇತ — ಇಷ್ಟನ್ನೇ ಕಳುಹಿಸುತ್ತದೆ. ನಿಮ್ಮ ಹೆಸರಲ್ಲ, ಸಂಖ್ಯೆಯಲ್ಲ, ನಿಖರ ಸ್ಥಳವಲ್ಲ. ಕಾರ್ಯಕ್ರಮದ ನಂತರ ಏನನ್ನೂ ಇಟ್ಟುಕೊಳ್ಳುವುದಿಲ್ಲ.",
  "privacy.contributing": "ಹೆಸರಿಲ್ಲದೆ ಮಾಹಿತಿ ನೀಡುತ್ತಿದ್ದೀರಿ",
  "privacy.alertsOnlyMode": "ಎಚ್ಚರಿಕೆಗಳು ಮಾತ್ರ — ಮಾಹಿತಿ ನೀಡುತ್ತಿಲ್ಲ",
  "privacy.forget": "ಈ ಫೋನಿನಲ್ಲಿರುವ ಎಲ್ಲವನ್ನೂ ಅಳಿಸಿ",
  "privacy.forgotten": "ಅಳಿಸಲಾಗಿದೆ.",

  "notify.title": "ನಿಮ್ಮ ಹತ್ತಿರ ಜನಸಂದಣಿ ಹೆಚ್ಚುತ್ತಿದೆ",
  "notify.body": "{n} ಅಪಾಯಕಾರಿಯಾಗುತ್ತಿದೆ. ಸುರಕ್ಷಿತ ದಾರಿಗಾಗಿ ಟ್ಯಾಪ್ ಮಾಡಿ.",
};

const or: Record<StringKey, string> = {
  "common.offline": "ଅଫଲାଇନ୍",
  "common.updated": "{n} ଅପଡେଟ୍ ହୋଇଛି",
  "common.justNow": "ଏବେ",
  "common.minAgo": "{n} ମିନିଟ୍ ପୂର୍ବେ",
  "common.hoursAgo": "{n} ଘଣ୍ଟା ପୂର୍ବେ",
  "common.retry": "ପୁଣି ଚେଷ୍ଟା କରନ୍ତୁ",
  "common.settings": "ସେଟିଂସ୍",
  "common.language": "ଭାଷା",
  "common.role": "ଭୂମିକା",
  "common.people": "{n} ଜଣ",

  "consent.title": "କ୍ରାଉଡ୍‌ସିଲ୍ଡ ଆପଣ କିଏ ଜାଣିବା ବିନା ଆପଣଙ୍କୁ ସୁରକ୍ଷିତ ରଖେ।",
  "consent.body":
    "ଆପଣ ପରିସରର କେଉଁ ଅଞ୍ଚଳରେ ଅଛନ୍ତି ତାହା ମାତ୍ର ଆମେ ଲିପିବଦ୍ଧ କରୁ — ଆପଣଙ୍କ ସଠିକ ଅବସ୍ଥାନ କେବେ ନୁହେଁ, ଆପଣଙ୍କ ପରିଚୟ କେବେ ନୁହେଁ। ଆପଣଙ୍କ ଫୋନ୍ ନିଜେ ନିଜର ଅଞ୍ଚଳ ନିର୍ଣ୍ଣୟ କରି କେବଳ ତାହା ପଠାଏ। ଆପଣ ଏହାକୁ ଯେକୌଣସି ସମୟରେ ବନ୍ଦ କରିପାରିବେ ଏବଂ ତଥାପି ସୁରକ୍ଷା ସତର୍କତା ପାଇବେ।",
  "consent.contribute": "ନାମ ବିନା ସୁରକ୍ଷା ତଥ୍ୟ ଦିଅନ୍ତୁ",
  "consent.alertsOnly": "କେବଳ ସତର୍କତା",

  "role.visitor": "ଦର୍ଶନାର୍ଥୀ",
  "role.marshal": "ମାର୍ଶାଲ୍",

  "tab.home": "ମୂଳପୃଷ୍ଠା",
  "tab.map": "ମାନଚିତ୍ର",
  "tab.route": "ବାଟ",
  "tab.alerts": "ସତର୍କତା",
  "tab.report": "ଜଣାନ୍ତୁ",
  "tab.tasks": "କାର୍ଯ୍ୟ",
  "tab.brief": "ବିବରଣୀ",
  "tab.roster": "ଦଳ",

  "level.green": "ଆରାମଦାୟକ",
  "level.amber": "ଭିଡ଼",
  "level.orange": "ବହୁତ ଭିଡ଼",
  "level.red": "ବିପଜ୍ଜନକ",
  "level.critical": "ଅତି ଗମ୍ଭୀର",

  "home.yourZone": "ଆପଣ ଏଠାରେ ଅଛନ୍ତି",
  "home.locating": "ଆପଣଙ୍କ ଅଞ୍ଚଳ ଖୋଜାଯାଉଛି…",
  "home.outside": "ଆପଣ ପରିସର ଭିତରେ ନାହାନ୍ତି",
  "home.wait": "ପ୍ରାୟ {n} ମିନିଟ୍ ଅପେକ୍ଷା",
  "home.safeExit": "ବାହାରକୁ ଯିବାର ସୁରକ୍ଷିତ ବାଟ",

  "route.nearestExit": "ନିକଟତମ ସୁରକ୍ଷିତ ନିର୍ଗମ",
  "route.why": "ଏହି ବାଟ କାହିଁକି",
  "route.same": "ଏହା ହିଁ ସବୁଠାରୁ ଛୋଟ ବାଟ ମଧ୍ୟ।",
  "route.none": "ବର୍ତ୍ତମାନ କୌଣସି ବାଟ ଉପଲବ୍ଧ ନାହିଁ।",
  "route.unchecked": "ବର୍ତ୍ତମାନ ସୁରକ୍ଷିତ ବାଟ ଯାଞ୍ଚ କରାଯାଇପାରୁନାହିଁ।",
  "route.cached": "ସଞ୍ଚିତ ବାଟ — ପରିସ୍ଥିତି ବଦଳି ଥାଇପାରେ।",

  "alerts.none": "ଆପଣଙ୍କ ପାଖରେ କୌଣସି ସତର୍କତା ନାହିଁ।",

  "report.title": "କିଛି ଜଣାନ୍ତୁ",
  "report.category": "କଣ ଘଟୁଛି?",
  "report.describe": "ଅଧିକ ବିବରଣୀ (ଐଚ୍ଛିକ)",
  "report.photo": "ଫଟୋ ଯୋଡ଼ନ୍ତୁ",
  "report.send": "ପଠାନ୍ତୁ",
  "report.sent": "ପଠାଯାଇଛି। ଧନ୍ୟବାଦ।",
  "report.queued": "ସଞ୍ଚିତ ହେଲା। ନେଟୱାର୍କ ଆସିଲେ ପଠାଯିବ।",

  "cat.crowd_surge": "ଭିଡ଼ର ଚାପ",
  "cat.medical": "ଚିକିତ୍ସା",
  "cat.barricade": "ବ୍ୟାରିକେଡ୍",
  "cat.lost_person": "ହଜିଯାଇଥିବା ବ୍ୟକ୍ତି",
  "cat.other": "ଅନ୍ୟାନ୍ୟ",

  "task.none": "କୌଣସି କାର୍ଯ୍ୟ ଦିଆଯାଇନାହିଁ।",
  "task.accept": "ଗ୍ରହଣ କରନ୍ତୁ",
  "task.enRoute": "ବାଟରେ",
  "task.onSite": "ପହଞ୍ଚିଛି",
  "task.complete": "ସମ୍ପୂର୍ଣ୍ଣ",

  "brief.upstream": "{n} ଜଣ ଆପଣଙ୍କ ପାଖରେ ପହଞ୍ଚିବେ",
  "brief.eta": "{n} ମିନିଟ୍‌ରେ",
  "brief.nothing": "ବର୍ତ୍ତମାନ ଆପଣଙ୍କ ଆଡ଼କୁ କେହି ଆସୁନାହାନ୍ତି।",

  "roster.none": "ଅନ୍ୟ କୌଣସି ମାର୍ଶାଲ୍ ଜଣାଉ ନାହାନ୍ତି।",
  "roster.gaps": "ଏଠାରେ କୌଣସି ମାର୍ଶାଲ୍ ନାହିଁ",

  "privacy.title": "ଏହି ଆପ୍ କଣ ସଂଗ୍ରହ କରେ",
  "privacy.body":
    "ଆପଣଙ୍କ ଫୋନ୍ ପରିସରର କେଉଁ ଅଞ୍ଚଳରେ ଅଛି ତାହା ନିର୍ଣ୍ଣୟ କରି କେବଳ ସେହି ଅଞ୍ଚଳ, ଆପଣ କିପରି ଚାଲୁଛନ୍ତି, ଏବଂ ପ୍ରତି 15 ମିନିଟରେ ବଦଳୁଥିବା ଏକ ସଙ୍କେତ ପଠାଏ। ଆପଣଙ୍କ ନାମ ନୁହେଁ, ନମ୍ବର ନୁହେଁ, ସଠିକ ସ୍ଥାନ ନୁହେଁ। କାର୍ଯ୍ୟକ୍ରମ ପରେ କିଛି ରଖାଯାଏ ନାହିଁ।",
  "privacy.contributing": "ନାମ ବିନା ତଥ୍ୟ ଦେଉଛନ୍ତି",
  "privacy.alertsOnlyMode": "କେବଳ ସତର୍କତା — ତଥ୍ୟ ଦେଉନାହାନ୍ତି",
  "privacy.forget": "ଏହି ଫୋନରୁ ସବୁ ଲିଭାନ୍ତୁ",
  "privacy.forgotten": "ଲିଭାଇ ଦିଆଗଲା।",

  "notify.title": "ଆପଣଙ୍କ ପାଖରେ ଭିଡ଼ ବଢ଼ୁଛି",
  "notify.body": "{n} ବିପଜ୍ଜନକ ହେଉଛି। ସୁରକ୍ଷିତ ବାଟ ପାଇଁ ଟ୍ୟାପ୍ କରନ୍ତୁ।",
};

const STRINGS: Record<Lang, Record<StringKey, string>> = { bn, en, hi, kn, mr, or, ta, te };

/** One string, with `{n}` substituted. Falls back to English rather than to
 * the key: a missing translation should read as slightly wrong, never as
 * `route.none` on a screen someone is relying on. */
export function translate(lang: Lang, key: StringKey, n?: string | number): string {
  const value = STRINGS[lang]?.[key] ?? en[key];
  return n === undefined ? value : value.replace("{n}", String(n));
}

/** The device's language if it is one of the eight, English otherwise
 * (PRD §7.8's "device-locale default"). */
export function deviceLanguage(): Lang {
  for (const locale of getLocales()) {
    const code = locale.languageCode?.toLowerCase();
    if (code && (LANGUAGES as readonly string[]).includes(code)) return code as Lang;
  }
  return "en";
}
