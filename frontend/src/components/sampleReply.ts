import type { SpeechLangCode, WhatsAppComposer } from '../types'

// Each line is bound to both the stable concern ID and the complete source wording.
// These are local example replies, never a translation of an uploaded bill.
const source = [
  ['math:SUBTOTAL_MISMATCH', 'Subtotal check: listed items add up to ₹15600.00, while subtotal shows ₹16000.00 (difference ₹400.00).'],
  ['row:r1:cannot_judge', "Exact brand / grade / specification for 'Clutch overhaul' (₹8500.00)."],
  ['row:r3:vague_lump_sum', "Itemized breakdown for 'Misc consumables' (₹2400.00)."],
  ['row:r4:possible_overlap_double_bill', "Please explain what 'Clutch fitting' (₹1500.00) covers and how it differs from the other charges."],
  ['rule:GST_WITHOUT_GSTIN', 'GSTIN and proper GST tax invoice breakup since GST is charged.'],
  ['term:missing_warranty', 'Written warranty terms on parts and workmanship.'],
] as const

type Regional = Exclude<SpeechLangCode, 'hi-IN' | 'en-IN'>
type Lines = [string, string, string, string, string, string, string, string]
const examples: Record<Regional, Lines> = {
  'bn-IN': [
    'নমস্কার, হিসাবটি পাঠানোর জন্য ধন্যবাদ। কয়েকটি বিষয় জানতে চাই।',
    'সব খরচ যোগ করলে ₹15,600 হয়, কিন্তু উপমোট ₹16,000 লেখা। ₹400 পার্থক্য কেন?',
    '₹8,500-এর ক্লাচ মেরামতে কোন ব্র্যান্ডের কী মানের যন্ত্রাংশ লাগবে?',
    '₹2,400-এর বিবিধ সামগ্রীর আলাদা দাম জানাবেন?',
    'ক্লাচ লাগানোর ₹1,500 কীসের জন্য? অন্য খরচের সঙ্গে এর তফাত কী?',
    'GST নেওয়া হচ্ছে, তাই GSTIN ও করের বিবরণসহ বিল দেবেন।',
    'যন্ত্রাংশ ও কাজের ওয়ারেন্টির শর্ত লিখে দেবেন।',
    'দয়া করে সংশোধিত হিসাব পাঠাবেন। ধন্যবাদ।'],
  'ta-IN': [
    'வணக்கம், மதிப்பீட்டை அனுப்பியதற்கு நன்றி. சில விவரங்களைத் தெளிவுபடுத்த முடியுமா?',
    'செலவுகளைக் கூட்டினால் ₹15,600 வருகிறது. ஆனால் கூட்டுத்தொகை ₹16,000 என உள்ளது. ₹400 வித்தியாசம் ஏன்?',
    '₹8,500 கிளட்ச் பழுதுபார்ப்பில் பயன்படுத்தும் பாகங்களின் பிராண்ட், தரம் என்ன?',
    '₹2,400 இதர பொருட்களின் விலையைத் தனித்தனியாகத் தர முடியுமா?',
    'கிளட்ச் பொருத்தும் ₹1,500 கட்டணத்தில் என்ன அடங்கும்? மற்ற கட்டணங்களிலிருந்து இது எப்படி வேறுபடுகிறது?',
    'GST வசூலிப்பதால் GSTIN மற்றும் வரி விவரங்களுடன் பில் தரவும்.',
    'பாகங்களுக்கும் வேலைக்கும் உத்தரவாத நிபந்தனைகளை எழுத்தில் தரவும்.',
    'திருத்திய செலவு விவரங்களை அனுப்பவும். நன்றி.'],
  'te-IN': [
    'నమస్తే, అంచనా పంపినందుకు ధన్యవాదాలు. కొన్ని వివరాలు చెబుతారా?',
    'ఖర్చులు కలిపితే ₹15,600 వస్తోంది. ఉపమొత్తం ₹16,000 అని ఉంది. ₹400 తేడా ఎందుకు?',
    '₹8,500 క్లచ్ మరమ్మతుకు వాడే భాగాల బ్రాండ్, నాణ్యత వివరాలు ఏమిటి?',
    '₹2,400 ఇతర సామగ్రికి ఒక్కో వస్తువు ధర చెబుతారా?',
    'క్లచ్ అమర్చడానికి ₹1,500లో ఏ పనులున్నాయి? ఇతర ఛార్జీలతో తేడా ఏమిటి?',
    'GST వసూలు చేస్తున్నందున GSTIN, పన్ను వివరాలతో బిల్లు ఇవ్వండి.',
    'భాగాలకు, పనికి వారంటీ షరతులు రాతపూర్వకంగా ఇవ్వండి.',
    'సవరించిన ఖర్చుల వివరాలు పంపండి. ధన్యవాదాలు.'],
  'mr-IN': [
    'नमस्कार, अंदाजपत्रक पाठवल्याबद्दल धन्यवाद. काही मुद्दे स्पष्ट कराल का?',
    'खर्चाची बेरीज ₹15,600 येते, पण उपएकूण ₹16,000 आहे. ₹400 चा फरक कशामुळे आहे?',
    '₹8,500 च्या क्लच दुरुस्तीत कोणत्या ब्रँडचे आणि दर्जाचे भाग वापरणार आहात?',
    '₹2,400 च्या इतर साहित्याचा वस्तूनुसार खर्च सांगाल का?',
    'क्लच बसवण्याच्या ₹1,500 मध्ये कोणते काम आहे? इतर शुल्कांपेक्षा हे वेगळे कसे आहे?',
    'GST आकारत असल्याने GSTIN आणि कराचा तपशील असलेले बिल द्या.',
    'भाग आणि कामाच्या हमीच्या अटी लेखी द्या.',
    'कृपया सुधारित तपशील पाठवा. धन्यवाद.'],
  'gu-IN': [
    'નમસ્તે, અંદાજ મોકલવા બદલ આભાર. થોડા મુદ્દા સમજાવશો?',
    'ખર્ચનો સરવાળો ₹15,600 થાય છે, પણ પેટા સરવાળો ₹16,000 છે. ₹400નો તફાવત કેમ છે?',
    '₹8,500ની ક્લચ મરામતમાં કઈ બ્રાન્ડ અને ગુણવત્તાના ભાગો વપરાશે?',
    '₹2,400ની અન્ય સામગ્રીના અલગ અલગ ભાવ આપશો?',
    'ક્લચ ફિટિંગના ₹1,500માં શું સામેલ છે? આ બીજા ચાર્જથી કેવી રીતે અલગ છે?',
    'GST લીધો છે એટલે GSTIN અને કરની વિગત સાથે બિલ આપશો.',
    'ભાગો અને કામની વોરંટીની શરતો લખીને આપશો.',
    'કૃપા કરીને સુધારેલી વિગતો મોકલશો. આભાર.'],
  'kn-IN': [
    'ನಮಸ್ಕಾರ, ಅಂದಾಜು ಕಳುಹಿಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು. ಕೆಲವು ವಿವರಗಳನ್ನು ತಿಳಿಸುವಿರಾ?',
    'ವೆಚ್ಚಗಳನ್ನು ಕೂಡಿಸಿದರೆ ₹15,600 ಬರುತ್ತದೆ. ಉಪಮೊತ್ತ ₹16,000 ಎಂದಿದೆ. ₹400 ವ್ಯತ್ಯಾಸ ಏಕೆ?',
    '₹8,500 ಕ್ಲಚ್ ದುರಸ್ತಿಗೆ ಬಳಸುವ ಭಾಗಗಳ ಬ್ರ್ಯಾಂಡ್ ಮತ್ತು ಗುಣಮಟ್ಟ ಯಾವುದು?',
    '₹2,400 ಇತರ ಸಾಮಗ್ರಿಗಳ ಪ್ರತ್ಯೇಕ ಬೆಲೆ ತಿಳಿಸುವಿರಾ?',
    'ಕ್ಲಚ್ ಅಳವಡಿಸುವ ₹1,500 ಶುಲ್ಕದಲ್ಲಿ ಏನು ಸೇರಿದೆ? ಇತರ ಶುಲ್ಕಗಳಿಗಿಂತ ಇದು ಹೇಗೆ ಭಿನ್ನ?',
    'GST ವಿಧಿಸಿರುವುದರಿಂದ GSTIN ಮತ್ತು ತೆರಿಗೆ ವಿವರಗಳಿರುವ ಬಿಲ್ ಕೊಡಿ.',
    'ಭಾಗಗಳು ಮತ್ತು ಕೆಲಸದ ವಾರಂಟಿ ಷರತ್ತುಗಳನ್ನು ಬರೆದು ಕೊಡಿ.',
    'ದಯವಿಟ್ಟು ಪರಿಷ್ಕೃತ ವೆಚ್ಚಗಳ ವಿವರ ಕಳುಹಿಸಿ. ಧನ್ಯವಾದಗಳು.'],
  'ml-IN': [
    'നമസ്കാരം, എസ്റ്റിമേറ്റ് അയച്ചതിന് നന്ദി. ചില കാര്യങ്ങൾ വ്യക്തമാക്കാമോ?',
    'ചെലവുകൾ കൂട്ടിയാൽ ₹15,600 ആണ്. എന്നാൽ സബ്ടോട്ടൽ ₹16,000 എന്നാണ് എഴുതിയത്. ₹400 വ്യത്യാസം എന്തുകൊണ്ടാണ്?',
    '₹8,500 ക്ലച്ച് അറ്റകുറ്റപ്പണിക്ക് ഉപയോഗിക്കുന്ന ഭാഗങ്ങളുടെ ബ്രാൻഡും നിലവാരവും എന്താണ്?',
    '₹2,400 മറ്റു സാമഗ്രികളുടെ വില ഇനം തിരിച്ച് പറയാമോ?',
    'ക്ലച്ച് ഘടിപ്പിക്കാനുള്ള ₹1,500ൽ എന്തൊക്കെ ഉൾപ്പെടും? മറ്റു ചാർജുകളിൽ നിന്ന് ഇത് എങ്ങനെ വ്യത്യാസപ്പെടുന്നു?',
    'GST ഈടാക്കുന്നതിനാൽ GSTIN ഉം നികുതി വിവരങ്ങളും ചേർത്ത ബിൽ നൽകുക.',
    'ഭാഗങ്ങളുടെയും ജോലിയുടെയും വാറന്റി വ്യവസ്ഥകൾ എഴുതി നൽകുക.',
    'പുതുക്കിയ ചെലവുവിവരം അയയ്ക്കാമോ? നന്ദി.'],
  'pa-IN': [
    'ਸਤ ਸ੍ਰੀ ਅਕਾਲ, ਅੰਦਾਜ਼ਾ ਭੇਜਣ ਲਈ ਧੰਨਵਾਦ। ਕੁਝ ਗੱਲਾਂ ਸਪਸ਼ਟ ਕਰ ਸਕਦੇ ਹੋ?',
    'ਖਰਚੇ ਜੋੜ ਕੇ ₹15,600 ਬਣਦੇ ਹਨ ਪਰ ਸਬ-ਟੋਟਲ ₹16,000 ਲਿਖਿਆ ਹੈ। ₹400 ਦਾ ਫ਼ਰਕ ਕਿਉਂ ਹੈ?',
    '₹8,500 ਦੀ ਕਲੱਚ ਮੁਰੰਮਤ ਲਈ ਕਿਹੜੇ ਬ੍ਰਾਂਡ ਅਤੇ ਦਰਜੇ ਦੇ ਪੁਰਜ਼ੇ ਲੱਗਣਗੇ?',
    '₹2,400 ਦੇ ਹੋਰ ਸਾਮਾਨ ਦੀ ਵੱਖਰੀ ਵੱਖਰੀ ਕੀਮਤ ਦੱਸੋਗੇ?',
    'ਕਲੱਚ ਲਾਉਣ ਦੀ ₹1,500 ਫੀਸ ਵਿੱਚ ਕੀ ਸ਼ਾਮਲ ਹੈ? ਇਹ ਬਾਕੀ ਖਰਚਿਆਂ ਤੋਂ ਕਿਵੇਂ ਵੱਖਰੀ ਹੈ?',
    'GST ਲਿਆ ਜਾ ਰਿਹਾ ਹੈ, ਇਸ ਲਈ GSTIN ਤੇ ਟੈਕਸ ਦੇ ਵੇਰਵੇ ਵਾਲਾ ਬਿੱਲ ਦਿਓ।',
    'ਪੁਰਜ਼ਿਆਂ ਅਤੇ ਕੰਮ ਦੀ ਵਾਰੰਟੀ ਦੀਆਂ ਸ਼ਰਤਾਂ ਲਿਖ ਕੇ ਦਿਓ।',
    'ਕਿਰਪਾ ਕਰਕੇ ਸੋਧਿਆ ਹਿਸਾਬ ਭੇਜ ਦਿਓ। ਧੰਨਵਾਦ।'],
  'od-IN': [
    'ନମସ୍କାର, ଖର୍ଚ୍ଚ ଅନୁମାନ ପଠାଇଥିବାରୁ ଧନ୍ୟବାଦ। କିଛି କଥା ବୁଝାଇବେ କି?',
    'ଖର୍ଚ୍ଚ ଯୋଗ କଲେ ₹15,600 ହେଉଛି, କିନ୍ତୁ ଉପମୋଟ ₹16,000 ଲେଖାଅଛି। ₹400 ତଫାତ କାହିଁକି?',
    '₹8,500 କ୍ଲଚ୍ ମରାମତିରେ କେଉଁ ବ୍ରାଣ୍ଡ ଓ ମାନର ଯନ୍ତ୍ରାଂଶ ଲାଗିବ?',
    '₹2,400 ଅନ୍ୟାନ୍ୟ ସାମଗ୍ରୀର ଅଲଗା ଅଲଗା ଦାମ ଜଣାଇବେ କି?',
    'କ୍ଲଚ୍ ଲଗାଇବାର ₹1,500 ଭିତରେ କେଉଁ କାମ ଅଛି? ଏହା ଅନ୍ୟ ଦେୟଠାରୁ କିପରି ଅଲଗା?',
    'GST ନେଉଥିବାରୁ GSTIN ଓ ଟିକସ ବିବରଣୀ ସହିତ ବିଲ୍ ଦିଅନ୍ତୁ।',
    'ଯନ୍ତ୍ରାଂଶ ଓ କାମର ୱାରେଣ୍ଟି ସର୍ତ୍ତ ଲେଖି ଦିଅନ୍ତୁ।',
    'ଦୟାକରି ସଂଶୋଧିତ ଖର୍ଚ୍ଚ ବିବରଣୀ ପଠାନ୍ତୁ। ଧନ୍ୟବାଦ।'],
}

// These phrases are authored examples. Match each printed label and use the
// source's rupee strings without parsing them as floating-point numbers.
type Phrase = 'intro' | 'rate' | 'gst' | 'spec' | 'subtotal' | 'freight' | 'origin' | 'items' | 'package' | 'outside' | 'duty' | 'duplicate' | 'credit' | 'refund'
const phrases: Record<Regional, Record<Phrase, string>> = {
  "bn-IN": {
    "intro": "নমস্কার, এই হিসাবের কয়েকটি বিষয় বুঝিয়ে দেবেন?",
    "rate": "পরিমাণ × দর অনুযায়ী {0} হয়। লেখা আছে {1}। মিলিয়ে দেখবেন?",
    "gst": "কিছু দামে GST অন্তর্ভুক্ত। আলাদা করে আবার যোগ হয়নি তো?",
    "spec": "কোন ব্র্যান্ড, গ্রেড আর কী কী কাজ ধরা হয়েছে?",
    "subtotal": "যোগফল {0}, উপমোট {1}। {2} তফাত কেন?",
    "freight": "কত ওজন বা আয়তন, কী দর আর কোন পথের খরচ ধরা হয়েছে?",
    "origin": "ভাড়ায় কোন প্রস্থান খরচ আছে? আলাদা টার্মিনাল ফি দেখাবেন?",
    "items": "প্রতিটি খরচের পরিমাণ আর একক দর জানাবেন?",
    "package": "প্যাকেজে কোন পরিষেবা ও সামগ্রী আছে? কী বাদ আছে?",
    "outside": "এই খরচ প্যাকেজের বাইরে কোথায় লেখা আছে দেখাবেন?",
    "duty": "এজেন্টের ফি থেকে আলাদা করে শুল্কের হিসাব আর রসিদ দেবেন?",
    "duplicate": "একাধিকবার লেখা আছে। প্রতিবার কি আলাদা কাজ হয়েছে?",
    "credit": "এই কাটতির হিসাব আর রসিদ দেবেন?",
    "refund": "জামানতের কত টাকা কবে ফেরত পাব?"
  },
  "ta-IN": {
    "intro": "வணக்கம், இந்தக் கணக்கில் சில விவரங்களை விளக்க முடியுமா?",
    "rate": "அளவு × விலை கணக்கில் {0} வருகிறது. {1} என்று உள்ளது. சரிபார்ப்பீர்களா?",
    "gst": "சில விலைகளில் GST அடங்கும். மீண்டும் சேர்க்கப்படவில்லையே?",
    "spec": "எந்த பிராண்ட், என்ன தரம், என்னென்ன வேலைகள் அடங்கும்?",
    "subtotal": "கூட்டினால் {0}, துணை மொத்தம் {1}. {2} வித்தியாசம் ஏன்?",
    "freight": "எந்த எடை அல்லது கன அளவு, என்ன கட்டணம், பயணத்தின் எந்தப் பகுதிகள் அடங்கும்?",
    "origin": "புறப்படும் இடத்தின் எந்தச் செலவுகள் அடங்கும்? தனி முனையக் கட்டணங்களைக் காட்டுவீர்களா?",
    "items": "ஒவ்வொரு கட்டணத்துக்கும் அளவும் அலகு விலையும் தர முடியுமா?",
    "package": "தொகுப்பில் என்ன சேவைகள், பொருட்கள் அடங்கும்? எவை அடங்காது?",
    "outside": "இந்தச் செலவு தொகுப்பில் அடங்காது என எங்கே உள்ளது?",
    "duty": "முகவர் கட்டணத்திலிருந்து தனியாக சுங்க வரிக் கணக்கையும் ரசீதையும் தர முடியுமா?",
    "duplicate": "பல முறை உள்ளது. ஒவ்வொன்றும் தனித்தனி வேலையா?",
    "credit": "இந்தப் பிடித்தத்தின் விவரமும் ரசீதும் தர முடியுமா?",
    "refund": "முன்பணத்தில் எவ்வளவு எப்போது திரும்பக் கிடைக்கும்?"
  },
  "te-IN": {
    "intro": "నమస్కారం, ఈ లెక్కలో కొన్ని వివరాలు చెబుతారా?",
    "rate": "పరిమాణం × ధర ప్రకారం {0} వస్తుంది. {1} అని ఉంది. సరిచూస్తారా?",
    "gst": "కొన్ని ధరల్లో GST ఉంది. మళ్లీ కలపలేదని నిర్ధారిస్తారా?",
    "spec": "ఏ బ్రాండ్, ఏ గ్రేడ్, ఏ పనులు ఇందులో ఉన్నాయి?",
    "subtotal": "కలిపితే {0}, ఉపమొత్తం {1}. {2} తేడా ఎందుకు?",
    "freight": "ఏ బరువు లేదా ఘనపరిమాణం, ఏ రేటు, ప్రయాణంలో ఏ భాగాలు లెక్కించారు?",
    "origin": "రవాణా మొదలయ్యే చోట ఏ ఖర్చులు కలిపారు? విడి టెర్మినల్ ఫీజు చూపిస్తారా?",
    "items": "ప్రతి ఖర్చుకూ పరిమాణం, యూనిట్ ధర చెబుతారా?",
    "package": "ప్యాకేజీలో ఏ సేవలు, సామగ్రి ఉన్నాయి? వేటిని మినహాయించారు?",
    "outside": "ఈ ఖర్చు ప్యాకేజీకి బయట అని ఎక్కడ ఉందో చూపిస్తారా?",
    "duty": "ఏజెంట్ ఫీజు నుంచి విడిగా కస్టమ్స్ సుంకం లెక్క, రసీదు ఇస్తారా?",
    "duplicate": "ఒకటి కంటే ఎక్కువసార్లు ఉంది. ఒక్కోసారి వేరే పని చేశారా?",
    "credit": "ఈ కోత వివరాలు, రసీదు ఇస్తారా?",
    "refund": "డిపాజిట్‌లో ఎంత డబ్బు ఎప్పుడు తిరిగి వస్తుంది?"
  },
  "mr-IN": {
    "intro": "नमस्कार, या हिशेबातील काही मुद्दे स्पष्ट कराल का?",
    "rate": "प्रमाण × दर यानुसार {0} होतात. {1} लिहिले आहेत. तपासाल का?",
    "gst": "काही दरांत GST समाविष्ट आहे. तो पुन्हा जोडलेला नाही ना?",
    "spec": "कोणता ब्रँड, दर्जा आणि नेमके कोणते काम यात आहे?",
    "subtotal": "बेरीज {0}, उपएकूण {1}. {2} फरक का आहे?",
    "freight": "किती वजन किंवा घनफळ, कोणता दर आणि प्रवासाचे कोणते टप्पे धरले आहेत?",
    "origin": "माल पाठवण्याच्या ठिकाणचे कोणते खर्च भाड्यात आहेत? वेगळे टर्मिनल शुल्क दाखवाल का?",
    "items": "प्रत्येक खर्चाचे प्रमाण आणि एककाचा दर कळवाल का?",
    "package": "पॅकेजमध्ये कोणत्या सेवा आणि साहित्य आहेत? काय वगळले आहे?",
    "outside": "हा खर्च पॅकेजबाहेर असल्याचे कुठे नमूद आहे?",
    "duty": "एजंटच्या फीपासून वेगळा सीमाशुल्काचा हिशेब आणि पावती द्याल का?",
    "duplicate": "एकापेक्षा जास्त नोंदी आहेत. प्रत्येक वेळी वेगळे काम झाले का?",
    "credit": "या कपातीचा तपशील आणि पावती द्याल का?",
    "refund": "ठेवीतून किती रक्कम कधी परत मिळेल?"
  },
  "gu-IN": {
    "intro": "નમસ્તે, આ હિસાબની થોડી વિગતો સમજાવશો?",
    "rate": "જથ્થો × ભાવ પ્રમાણે {0} થાય છે. {1} લખ્યું છે. તપાસશો?",
    "gst": "કેટલાક ભાવમાં GST સામેલ છે. ફરી ઉમેરાયો નથી ને?",
    "spec": "કઈ બ્રાન્ડ, કયો ગ્રેડ અને કયું કામ સામેલ છે?",
    "subtotal": "સરવાળો {0}, પેટાસરવાળો {1}. {2}નો તફાવત કેમ?",
    "freight": "કેટલું વજન કે ઘનફળ, કયો દર અને માર્ગના કયા ભાગ ગણ્યા છે?",
    "origin": "માલ મોકલવાના સ્થળના કયા ખર્ચ ભાડામાં છે? અલગ ટર્મિનલ ફી બતાવશો?",
    "items": "દરેક ખર્ચનો જથ્થો અને એકમદીઠ ભાવ આપશો?",
    "package": "પેકેજમાં કઈ સેવાઓ અને સામગ્રી છે? શું બાકાત છે?",
    "outside": "આ ખર્ચ પેકેજની બહાર છે એવું ક્યાં લખ્યું છે તે બતાવશો?",
    "duty": "એજન્ટની ફીથી અલગ કસ્ટમ ડ્યૂટીનો હિસાબ અને રસીદ આપશો?",
    "duplicate": "એકથી વધુ વાર લખ્યું છે. દરેક વખતે અલગ કામ થયું હતું?",
    "credit": "આ કપાતની વિગત અને રસીદ આપશો?",
    "refund": "ડિપોઝિટમાંથી કેટલા પૈસા ક્યારે પાછા મળશે?"
  },
  "kn-IN": {
    "intro": "ನಮಸ್ಕಾರ, ಈ ಲೆಕ್ಕದ ಕೆಲವು ವಿವರಗಳನ್ನು ತಿಳಿಸುತ್ತೀರಾ?",
    "rate": "ಪ್ರಮಾಣ × ದರದ ಪ್ರಕಾರ {0} ಆಗುತ್ತದೆ. {1} ಎಂದು ಬರೆದಿದೆ. ಪರಿಶೀಲಿಸುತ್ತೀರಾ?",
    "gst": "ಕೆಲವು ದರಗಳಲ್ಲಿ GST ಸೇರಿದೆ. ಮತ್ತೆ ಸೇರಿಸಿಲ್ಲ ತಾನೇ?",
    "spec": "ಯಾವ ಬ್ರ್ಯಾಂಡ್, ಗುಣಮಟ್ಟ ಮತ್ತು ಯಾವ ಕೆಲಸಗಳು ಸೇರಿವೆ?",
    "subtotal": "ಕೂಡಿಸಿದರೆ {0}, ಉಪಮೊತ್ತ {1}. {2} ವ್ಯತ್ಯಾಸ ಏಕೆ?",
    "freight": "ಎಷ್ಟು ತೂಕ ಅಥವಾ ಗಾತ್ರ, ಯಾವ ದರ ಮತ್ತು ಪ್ರಯಾಣದ ಯಾವ ಭಾಗಗಳನ್ನು ಲೆಕ್ಕ ಹಾಕಿದ್ದೀರಿ?",
    "origin": "ಸರಕು ಹೊರಡುವ ಸ್ಥಳದ ಯಾವ ವೆಚ್ಚಗಳು ಸೇರಿವೆ? ಪ್ರತ್ಯೇಕ ಟರ್ಮಿನಲ್ ಶುಲ್ಕ ತೋರಿಸುತ್ತೀರಾ?",
    "items": "ಪ್ರತಿ ವೆಚ್ಚದ ಪ್ರಮಾಣ ಮತ್ತು ಘಟಕದ ದರ ತಿಳಿಸುತ್ತೀರಾ?",
    "package": "ಪ್ಯಾಕೇಜಿನಲ್ಲಿ ಯಾವ ಸೇವೆಗಳು ಮತ್ತು ಸಾಮಗ್ರಿ ಸೇರಿವೆ? ಏನು ಹೊರಗಿಟ್ಟಿದ್ದೀರಿ?",
    "outside": "ಈ ವೆಚ್ಚ ಪ್ಯಾಕೇಜಿನಲ್ಲಿ ಸೇರಿಲ್ಲ ಎಂದು ಎಲ್ಲಿ ಬರೆದಿದೆ?",
    "duty": "ಏಜೆಂಟ್ ಶುಲ್ಕದಿಂದ ಪ್ರತ್ಯೇಕವಾಗಿ ಸೀಮಾಸುಂಕದ ಲೆಕ್ಕ ಮತ್ತು ರಸೀದಿ ಕೊಡುತ್ತೀರಾ?",
    "duplicate": "ಒಂದಕ್ಕಿಂತ ಹೆಚ್ಚು ಬಾರಿ ಇದೆ. ಪ್ರತಿಯೊಂದೂ ಬೇರೆ ಕೆಲಸವೇ?",
    "credit": "ಈ ಕಡಿತದ ವಿವರ ಮತ್ತು ರಸೀದಿ ಕೊಡುತ್ತೀರಾ?",
    "refund": "ಠೇವಣಿಯಲ್ಲಿ ಎಷ್ಟು ಹಣ ಯಾವಾಗ ಹಿಂದಿರುಗುತ್ತದೆ?"
  },
  "ml-IN": {
    "intro": "നമസ്കാരം, ഈ കണക്കിലെ ചില കാര്യങ്ങൾ വിശദീകരിക്കാമോ?",
    "rate": "അളവ് × നിരക്ക് പ്രകാരം {0} ആണ്. എഴുതിയിരിക്കുന്നത് {1}. പരിശോധിക്കാമോ?",
    "gst": "ചില നിരക്കുകളിൽ GST ഉൾപ്പെടുന്നു. വീണ്ടും ചേർത്തിട്ടില്ലല്ലോ?",
    "spec": "ഏത് ബ്രാൻഡ്, ഏത് ഗ്രേഡ്, എന്തൊക്കെ ജോലികൾ ഉൾപ്പെടുന്നു?",
    "subtotal": "കൂട്ടിയാൽ {0}, ഉപമൊത്തം {1}. {2} വ്യത്യാസം എന്തുകൊണ്ടാണ്?",
    "freight": "എത്ര ഭാരം അല്ലെങ്കിൽ വ്യാപ്തി, എന്ത് നിരക്ക്, യാത്രയുടെ ഏതൊക്കെ ഘട്ടങ്ങൾ ഉൾപ്പെടുന്നു?",
    "origin": "ചരക്ക് അയക്കുന്ന സ്ഥലത്തെ ഏത് ചെലവുകൾ ഉൾപ്പെടുന്നു? പ്രത്യേക ടെർമിനൽ ഫീസ് കാണിക്കാമോ?",
    "items": "ഓരോ ചെലവിന്റെയും അളവും യൂണിറ്റ് നിരക്കും തരാമോ?",
    "package": "പാക്കേജിൽ ഏതൊക്കെ സേവനങ്ങളും സാധനങ്ങളും ഉണ്ട്? എന്തൊക്കെ ഒഴിവാക്കി?",
    "outside": "ഈ ചെലവ് പാക്കേജിൽ ഇല്ലെന്ന് എവിടെയാണ് പറഞ്ഞിരിക്കുന്നത്?",
    "duty": "ഏജന്റ് ഫീസിൽ നിന്ന് വേർതിരിച്ച് കസ്റ്റംസ് തീരുവയുടെ കണക്കും രസീതും തരാമോ?",
    "duplicate": "ഒന്നിലേറെ തവണ കാണുന്നു. ഓരോന്നും വേറെ ജോലിയാണോ?",
    "credit": "ഈ കുറവിന്റെ വിശദാംശങ്ങളും രസീതും തരാമോ?",
    "refund": "നിക്ഷേപത്തിൽ നിന്ന് എത്ര രൂപ എപ്പോൾ തിരികെ കിട്ടും?"
  },
  "pa-IN": {
    "intro": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ, ਇਸ ਹਿਸਾਬ ਦੇ ਕੁਝ ਵੇਰਵੇ ਸਮਝਾ ਦਿਓਗੇ?",
    "rate": "ਮਾਤਰਾ × ਦਰ ਮੁਤਾਬਕ {0} ਬਣਦੇ ਹਨ। ਲਿਖੇ {1} ਹਨ। ਚੈੱਕ ਕਰੋਗੇ?",
    "gst": "ਕੁਝ ਕੀਮਤਾਂ ਵਿੱਚ GST ਸ਼ਾਮਲ ਹੈ। ਦੁਬਾਰਾ ਤਾਂ ਨਹੀਂ ਜੋੜਿਆ?",
    "spec": "ਕਿਹੜਾ ਬ੍ਰਾਂਡ, ਕਿਹੜਾ ਗ੍ਰੇਡ ਤੇ ਕਿਹੜਾ ਕੰਮ ਸ਼ਾਮਲ ਹੈ?",
    "subtotal": "ਜੋੜ {0} ਹੈ, ਉਪ ਕੁੱਲ {1} ਹੈ। {2} ਦਾ ਫ਼ਰਕ ਕਿਉਂ?",
    "freight": "ਕਿੰਨਾ ਭਾਰ ਜਾਂ ਆਇਤਨ, ਕਿਹੜੀ ਦਰ ਤੇ ਸਫ਼ਰ ਦੇ ਕਿਹੜੇ ਹਿੱਸੇ ਗਿਣੇ ਹਨ?",
    "origin": "ਮਾਲ ਭੇਜਣ ਵਾਲੀ ਥਾਂ ਦੇ ਕਿਹੜੇ ਖ਼ਰਚੇ ਕਿਰਾਏ ਵਿੱਚ ਹਨ? ਵੱਖਰੀ ਟਰਮੀਨਲ ਫੀਸ ਦਿਖਾਓਗੇ?",
    "items": "ਹਰ ਖ਼ਰਚੇ ਦੀ ਮਾਤਰਾ ਤੇ ਪ੍ਰਤੀ ਇਕਾਈ ਦਰ ਦੱਸੋਗੇ?",
    "package": "ਪੈਕੇਜ ਵਿੱਚ ਕਿਹੜੀਆਂ ਸੇਵਾਵਾਂ ਤੇ ਸਮਾਨ ਹਨ? ਕੀ ਸ਼ਾਮਲ ਨਹੀਂ ਹੈ?",
    "outside": "ਇਹ ਖ਼ਰਚਾ ਪੈਕੇਜ ਤੋਂ ਬਾਹਰ ਕਿੱਥੇ ਲਿਖਿਆ ਹੈ?",
    "duty": "ਏਜੰਟ ਦੀ ਫੀਸ ਤੋਂ ਵੱਖਰਾ ਕਸਟਮ ਡਿਊਟੀ ਦਾ ਹਿਸਾਬ ਤੇ ਰਸੀਦ ਦਿਓਗੇ?",
    "duplicate": "ਇੱਕ ਤੋਂ ਵੱਧ ਵਾਰ ਲਿਖਿਆ ਹੈ। ਕੀ ਹਰ ਵਾਰ ਵੱਖਰਾ ਕੰਮ ਹੋਇਆ?",
    "credit": "ਇਸ ਕਟੌਤੀ ਦੇ ਵੇਰਵੇ ਤੇ ਰਸੀਦ ਦਿਓਗੇ?",
    "refund": "ਜਮ੍ਹਾਂ ਰਕਮ ਵਿੱਚੋਂ ਕਿੰਨੇ ਪੈਸੇ ਕਦੋਂ ਵਾਪਸ ਮਿਲਣਗੇ?"
  },
  "od-IN": {
    "intro": "ନମସ୍କାର, ଏହି ହିସାବର କିଛି କଥା ବୁଝାଇବେ କି?",
    "rate": "ପରିମାଣ × ଦର ଅନୁସାରେ {0} ହେଉଛି। ଲେଖା ଅଛି {1}। ଦେଖିବେ କି?",
    "gst": "କିଛି ଦରରେ GST ସାମିଲ ଅଛି। ପୁଣି ଯୋଗ ହୋଇନି ତ?",
    "spec": "କେଉଁ ବ୍ରାଣ୍ଡ, ମାନ ଓ କେଉଁ କାମ ସାମିଲ ଅଛି?",
    "subtotal": "ଯୋଗ କଲେ {0}, ଉପମୋଟ {1}। {2} ତଫାତ କାହିଁକି?",
    "freight": "କେତେ ଓଜନ ବା ଆୟତନ, କେଉଁ ଦର ଓ ଯାତ୍ରାର କେଉଁ ଅଂଶ ହିସାବ କରିଛନ୍ତି?",
    "origin": "ମାଲ ପଠାଇବା ସ୍ଥାନର କେଉଁ ଖର୍ଚ୍ଚ ଭଡ଼ାରେ ଅଛି? ଅଲଗା ଟର୍ମିନାଲ ଫି ଦେଖାଇବେ କି?",
    "items": "ପ୍ରତି ଖର୍ଚ୍ଚର ପରିମାଣ ଓ ଏକକ ଦର ଜଣାଇବେ କି?",
    "package": "ପ୍ୟାକେଜରେ କେଉଁ ସେବା ଓ ସାମଗ୍ରୀ ଅଛି? କଣ ବାଦ ପଡ଼ିଛି?",
    "outside": "ଏହି ଖର୍ଚ୍ଚ ପ୍ୟାକେଜରେ ନାହିଁ ବୋଲି କେଉଁଠି ଲେଖା ଅଛି?",
    "duty": "ଏଜେଣ୍ଟ ଫି ଠାରୁ ଅଲଗା କରି ସୀମାଶୁଳ୍କର ହିସାବ ଓ ରସିଦ ଦେବେ କି?",
    "duplicate": "ଏକାଧିକ ଥର ଲେଖା ଅଛି। ପ୍ରତିଥର ଅଲଗା କାମ ହୋଇଛି କି?",
    "credit": "ଏହି କଟୋତିର ବିବରଣୀ ଓ ରସିଦ ଦେବେ କି?",
    "refund": "ଜମା ଟଙ୍କାରୁ କେତେ କେବେ ଫେରି ପାଇବି?"
  }
}

type Sample = {
  opener: string
  closer: string | null
  points: readonly (readonly [string, string, Exclude<Phrase,'intro'> | 'taxInvoice' | 'warranty', string])[]
}
const otherSamples: Record<string, Sample> = {
  "synthetic_contractor": {
    "opener": "Hi, thanks for sharing the estimate. Could you clarify the following?",
    "closer": "Please send the updated breakdown for review. Thank you!",
    "points": [
      [
        "math:ROW_ARITHMETIC_MISMATCH:r2",
        "'Wall putty bags': qty × rate comes to ₹2600.00, not ₹2900.00.",
        "rate",
        "Wall putty bags"
      ],
      [
        "math:POSSIBLE_DOUBLE_GST:r3",
        "Some items already mention GST included while separate GST is added below — please confirm GST isn't counted twice.",
        "gst",
        ""
      ],
      [
        "row:r1:cannot_judge",
        "Exact brand / grade / specification for '2BHK Painting work lump sum' (₹24000.00).",
        "spec",
        "2BHK Painting work lump sum"
      ],
      [
        "rule:GST_WITHOUT_GSTIN",
        "GSTIN and proper GST tax invoice breakup since GST is charged.",
        "taxInvoice",
        ""
      ],
      [
        "term:missing_warranty",
        "Written warranty terms on parts and workmanship.",
        "warranty",
        ""
      ]
    ]
  },
  "synthetic_export": {
    "opener": "Hi, could you share the itemised breakdown for the export bill?",
    "closer": null,
    "points": [
      [
        "math:SUBTOTAL_MISMATCH",
        "Subtotal check: listed items add up to ₹215000.00, while subtotal shows ₹218000.00 (difference ₹3000.00).",
        "subtotal",
        ""
      ],
      [
        "row:r1:freight_basis",
        "Air freight (₹178000.00) — Which weight or volume was billed, at what rate, and which parts of the journey are included?",
        "freight",
        "Air freight"
      ],
      [
        "row:r2:origin_fees",
        "Terminal handling (₹22500.00) — Which origin charges are included in the freight quote? Please show any separate terminal fees.",
        "origin",
        "Terminal handling"
      ],
      [
        "row:r3:itemisation",
        "Documentation (₹8500.00) — Please list the individual charges with quantities and unit prices.",
        "items",
        "Documentation"
      ]
    ]
  },
  "synthetic_hospital": {
    "opener": "Hi, could you share the itemised breakdown for the hospital bill?",
    "closer": null,
    "points": [
      [
        "row:r1:package_scope",
        "Care package (₹85000.00) — Which services and supplies are included in the package? Please list exclusions.",
        "package",
        "Care package"
      ],
      [
        "row:r2:separate_charge",
        "Room charges (₹12000.00) — Is this separate charge outside the package? Please show the relevant exclusion.",
        "outside",
        "Room charges"
      ],
      [
        "row:r3:separate_charge",
        "Consumables (₹9500.00) — Is this separate charge outside the package? Please show the relevant exclusion.",
        "outside",
        "Consumables"
      ]
    ]
  },
  "synthetic_import": {
    "opener": "Hi, could you share the itemised breakdown for the import bill?",
    "closer": null,
    "points": [
      [
        "math:ROW_ARITHMETIC_MISMATCH:r3",
        "'Storage days': qty × rate comes to ₹22500.00, not ₹18000.00.",
        "rate",
        "Storage days"
      ],
      [
        "row:r1:freight_basis",
        "Ocean freight (₹146000.00) — Which weight or volume was billed, at what rate, and which parts of the journey are included?",
        "freight",
        "Ocean freight"
      ],
      [
        "row:r2:duty_proof",
        "Customs duty (₹96000.00) — Please share the duty calculation and payment receipt separately from the agent fee.",
        "duty",
        "Customs duty"
      ],
      [
        "row:r4:itemisation",
        "Agency fee (₹12000.00) — Please list the individual charges with quantities and unit prices.",
        "items",
        "Agency fee"
      ]
    ]
  },
  "synthetic_landlord": {
    "opener": "Hi, thank you for sharing the deposit settlement. Could you clarify the deductions?",
    "closer": null,
    "points": [
      [
        "math:DUPLICATE_ROW:r3:r4",
        "‘Geyser servicing’ appears more than once. Could you confirm whether each entry covers separate work?",
        "duplicate",
        "Geyser servicing"
      ],
      [
        "row:r1:vague_lump_sum",
        "Please share the breakdown and receipt for the deduction ‘One month rent painting deduction’ (₹28000.00).",
        "credit",
        "One month rent painting deduction"
      ],
      [
        "row:r2:vague_lump_sum",
        "Please share the breakdown and receipt for the deduction ‘Deep cleaning lump sum’ (₹5500.00).",
        "credit",
        "Deep cleaning lump sum"
      ],
      [
        "rule:GST_WITHOUT_GSTIN",
        "GSTIN and proper GST tax invoice breakup since GST is charged.",
        "taxInvoice",
        ""
      ],
      [
        "settlement:refund",
        "Could you confirm the remaining deposit refund and expected payment date?",
        "refund",
        ""
      ]
    ]
  }
}

export function sampleReplies(composer: WhatsAppComposer, selected: WhatsAppComposer['points'], sampleId: string) {
  const garage = sampleId === 'synthetic_garage'
  const sample = Object.hasOwn(otherSamples, sampleId) ? otherSamples[sampleId] : undefined
  if (!garage && !sample) return null
  const reference = sample?.points ?? source
  const opener = sample?.opener ?? 'Hi, thanks for sharing the estimate. Could you clarify the following?'
  const closer = sample ? sample.closer : 'Please send the updated breakdown for review. Thank you!'
  if (!selected.length || composer.opener.en !== opener || (composer.closer?.en ?? null) !== closer ||
    composer.points.length !== reference.length ||
    !reference.every(([id,en]) => composer.points.some(p => p.id === id && p.en === en))) return null
  const indices = selected.map(p => reference.findIndex(([id,en]) => p.id === id && p.en === en))
  if (indices.includes(-1) || new Set(indices).size !== indices.length) return null
  return (lang: SpeechLangCode) => {
    if (lang === 'hi-IN' || lang === 'en-IN') return ''
    const lines = examples[lang]
    const words = phrases[lang]
    function line(i: number) {
      if (!sample) return lines[i+1]
      const [,en,key,label] = sample.points[i]
      if (key === 'taxInvoice') return lines[5]
      if (key === 'warranty') return lines[6]
      const values = en.match(/₹[\d,]+(?:\.\d+)?/g) ?? []
      const value = values.length === 1 ? ' (' + values[0] + ')' : ''
      const prompt = words[key].replace(/\{(\d)\}/g, (_,n) => values[Number(n)])
      return label ? label + value + ' — ' + prompt : prompt
    }
    const body = indices.map((i,n) => (n+1) + '. ' + line(i)).join('\n')
    return [garage ? lines[0] : words.intro, body, closer ? lines[7] : ''].filter(Boolean).join('\n\n')
  }
}
