import { useState } from 'react'
import type { LangCode, VendorType } from '../types'

interface PushbackItem {
  id: string
  sectors: VendorType[]
  claim: string
  replies: {
    hinglish: string
    en: string
    hi: string
  }
}

const PUSHBACKS: PushbackItem[] = [
  {
    id: 'consumables',
    sectors: ['garage', 'home_service', 'electronics', 'electrician'],
    claim: '“Misc consumables are a fixed charge on every job.”',
    replies: {
      hinglish: 'Samajh gaya. Bas kaun-kaun se items aur quantity ismein shamil hain, bill par likh dijiye taaki record clear rahe.',
      en: 'Understood. Could you list the items and quantities covered under consumables on the bill so the record is clear?',
      hi: 'समझ गया। कृपया इस शुल्क में शामिल वस्तुएँ और मात्रा बिल पर लिख दीजिए ताकि हिसाब स्पष्ट रहे।',
    },
  },
  {
    id: 'gst_cash',
    sectors: ['garage', 'contractor', 'retail', 'electronics', 'electrician', 'general', 'other'],
    claim: '“This is the cash rate — a GST invoice will add 18% extra.”',
    replies: {
      hinglish: 'Agar GST bill mein pehle se joda gaya hai toh GSTIN ke saath tax invoice chahiye; warna bina GST ke sahi total likh dijiye.',
      en: 'If GST is already added on this quote, please share a tax invoice with a valid GSTIN; otherwise please confirm the non-GST total in writing.',
      hi: 'यदि बिल में GST पहले से जुड़ा है तो कृपया मान्य GSTIN के साथ टैक्स इनवॉइस दें; अन्यथा बिना GST का सही कुल लिखकर दें।',
    },
  },
  {
    id: 'final_locked',
    sectors: ['garage', 'hospital', 'lab', 'import', 'export', 'general', 'other'],
    claim: '“The bill is already printed — it cannot be changed now.”',
    replies: {
      hinglish: 'Koi baat nahi — galat calculation ya extra item ke liye revised bill ya credit note issue kar dijiye, phir main payment settle kar deta hoon.',
      en: 'No problem — could you issue a revised bill or credit note for the arithmetic or extra line item before I settle the payment?',
      hi: 'कोई बात नहीं — कृपया गणना के अंतर या अतिरिक्त मद के लिए संशोधित बिल या क्रेडिट नोट जारी कर दें, उसके बाद मैं भुगतान कर दूँगा।',
    },
  },
  {
    id: 'rate_increase',
    sectors: ['contractor', 'garage', 'electrician', 'caterer', 'home_service'],
    claim: '“Material or labour rates went up after we gave the estimate.”',
    replies: {
      hinglish: 'Estimate ke baad koi rate badha tha toh uski pehle approval nahi hui thi. Please original estimate se compare karke revised breakup share kar dijiye.',
      en: 'The rate change was not confirmed before the work started. Please share a revised breakdown comparing the estimate with the updated charge.',
      hi: 'काम शुरू होने से पहले बढ़ी हुई दर की पुष्टि नहीं हुई थी। कृपया एस्टीमेट के साथ तुलना करके संशोधित विवरण साझा करें।',
    },
  },
  {
    id: 'hospital_package',
    sectors: ['hospital', 'lab', 'pharmacy'],
    claim: '“Our standard package does not separate room or consumable extras.”',
    replies: {
      hinglish: 'Main treatment par sawaal nahi kar raha — bas package mein kya included hai aur kaun se charges alag hain, uska itemised breakup chahiye.',
      en: 'I am not questioning the clinical care — I only need a written itemised list showing what the package includes and which charges are billed separately.',
      hi: 'मैं इलाज पर सवाल नहीं कर रहा — कृपया लिखित मदवार विवरण दें कि पैकेज में क्या शामिल है और कौन से शुल्क अलग से लगाए गए हैं।',
    },
  },
  {
    id: 'landlord_paint',
    sectors: ['landlord'],
    claim: '“Full flat painting deduction is our standard move-out policy.”',
    replies: {
      hinglish: 'Agreement mein normal wear-and-tear alag hota hai. Jo actual kaam hua hai, uska contractor bill ya receipt share kar dijiye.',
      en: 'Normal wear and tear is separate from chargeable damage. Please share the actual contractor invoice or receipt for any painting or cleaning deduction.',
      hi: 'सामान्य टूट-फूट अलग होती है। कृपया पेंटिंग या सफाई की कटौती के लिए असली कॉन्ट्रैक्टर बिल या रसीद साझा करें।',
    },
  },
  {
    id: 'counter_handover',
    sectors: ['garage', 'hospital', 'import', 'export', 'electronics', 'general', 'other'],
    claim: '“I only handle this counter — talk to the billing / workshop desk.”',
    replies: {
      hinglish: 'Theek hai, main unse baat kar lunga. Bas is line ka written note ya approval reference de dijiye taaki dono desk ke paas same figures rahein.',
      en: 'Sure, I will speak with them. Could you put the agreed amount or approval note in writing so both desks have the same figures?',
      hi: 'ठीक है, मैं उनसे बात कर लूँगा। कृपया तय रकम या स्वीकृति का विवरण लिखकर दे दें ताकि दोनों डेस्क के पास एक ही हिसाब रहे।',
    },
  },
]

export function PushbackGuide({ sector, lang }: { sector: VendorType; lang: LangCode }) {
  const [style, setStyle] = useState<'hinglish' | 'en' | 'hi'>(lang === 'hi-IN' ? 'hi' : 'hinglish')
  const [copiedId, setCopiedId] = useState<string>('')

  const ordered = [...PUSHBACKS].sort((a, b) => {
    const am = a.sectors.includes(sector) ? 0 : 1
    const bm = b.sectors.includes(sector) ? 0 : 1
    return am - bm
  })

  async function copyReply(id: string, text: string) {
    try {
      await navigator.clipboard.writeText(text)
      setCopiedId(id)
      setTimeout(() => setCopiedId((prev) => (prev === id ? '' : prev)), 2000)
    } catch {
      setCopiedId('')
    }
  }

  return (
    <details className="notes pushback-guide">
      <summary>If they push back — calm replies ({ordered.length})</summary>
      <div className="pushback-head">
        <p className="card-sub">Polite, bill-grounded responses for common counter pushbacks. Nothing is sent automatically.</p>
        <div className="mode-tabs" role="group" aria-label="Counter-reply language">
          {(['hinglish', 'en', 'hi'] as const).map((k) => (
            <button
              key={k}
              type="button"
              className={`mode-tab ${style === k ? 'active' : ''}`}
              onClick={() => setStyle(k)}
            >
              {k === 'hinglish' ? 'Hinglish' : k === 'hi' ? 'हिंदी' : 'English'}
            </button>
          ))}
        </div>
      </div>
      <div className="pushback-list">
        {ordered.map((item) => {
          const text = item.replies[style]
          const isMatch = item.sectors.includes(sector)
          return (
            <div key={item.id} className="pushback-item">
              <div className="pushback-claim">
                <strong>{item.claim}</strong>
                {isMatch && <span className="badge grey">Relevant</span>}
              </div>
              <p className="pushback-reply">{text}</p>
              <button
                type="button"
                className="text-action"
                onClick={() => void copyReply(item.id, text)}
              >
                {copiedId === item.id ? 'Copied. Nothing was sent.' : 'Copy reply'}
              </button>
            </div>
          )
        })}
      </div>
    </details>
  )
}
