"""The words for `<`, `>`, `<=` and `>=`, per language of the reply. Private; stdlib only.

One row per language: (less than, greater than, at most, at least). They are said only where a
number stands right next to the sign, and stand where it stood ("jamais > 60" is "jamais
supérieur à 60"), except in the languages of `AFTER`, which put them after the value that follows
the sign ("60 초과"). A language with no row gets the English words: a
reply that says "greater than" in the wrong language still says what was written, and one that
says nothing may say the opposite ("never 60 °C").

Which rows were checked against written sources, and what is still doubtful, is in
`docs/reference.md`, "Comparison words". No native speaker has checked any.
"""
from __future__ import annotations

from typing import NamedTuple


class Words(NamedTuple):
    less: str
    greater: str
    at_most: str
    at_least: str


#: The fallback: an unknown language, and a call that names none.
FALLBACK = "en"

WORDS: dict[str, Words] = {
    "an": Words("menor que", "mayor que", "menor u igual que", "mayor u igual que"),
    "ar": Words("أصغر من", "أكبر من", "أصغر من أو يساوي", "أكبر من أو يساوي"),
    "ast": Words("menor que", "mayor que", "menor o igual que", "mayor o igual que"),
    "az": Words("kiçikdir", "böyükdür", "kiçik və ya bərabərdir", "böyük və ya bərabərdir"),
    "bg": Words("по-малко от", "по-голямо от", "по-малко или равно на",
                "по-голямо или равно на"),
    "bn": Words("এর কম", "এর বেশি", "বা তার কম", "বা তার বেশি"),
    "ca": Words("menor que", "major que", "menor o igual que", "major o igual que"),
    "cs": Words("menší než", "větší než", "menší nebo rovno", "větší nebo rovno"),
    "da": Words("mindre end", "større end", "mindre end eller lig med",
                "større end eller lig med"),
    "de": Words("kleiner als", "größer als", "kleiner oder gleich", "größer oder gleich"),
    "el": Words("μικρότερο από", "μεγαλύτερο από", "μικρότερο ή ίσο με",
                "μεγαλύτερο ή ίσο με"),
    "en": Words("less than", "greater than", "less than or equal to",
                "greater than or equal to"),
    "es": Words("menor que", "mayor que", "menor o igual que", "mayor o igual que"),
    "et": Words("väiksem kui", "suurem kui", "väiksem kui või võrdne", "suurem kui või võrdne"),
    "eu": Words("baino txikiagoa", "baino handiagoa", "edo txikiagoa", "edo handiagoa"),
    "fa": Words("کوچک\u200cتر از", "بزرگ\u200cتر از", "کوچک\u200cتر یا مساوی",
                "بزرگ\u200cتر یا مساوی"),
    "fi": Words("pienempi kuin", "suurempi kuin", "pienempi tai yhtä suuri kuin",
                "suurempi tai yhtä suuri kuin"),
    "fr": Words("inférieur à", "supérieur à", "inférieur ou égal à", "supérieur ou égal à"),
    "gl": Words("menor que", "maior que", "menor ou igual que", "maior ou igual que"),
    "he": Words("קטן מאשר", "גדול מאשר", "לכל היותר", "לפחות"),
    "hi": Words("से कम", "से अधिक", "या उससे कम", "या उससे अधिक"),
    "hr": Words("manje od", "veće od", "manje ili jednako", "veće ili jednako"),
    "hu": Words("kisebb, mint", "nagyobb, mint", "kisebb vagy egyenlő, mint",
                "nagyobb vagy egyenlő, mint"),
    "id": Words("lebih kecil dari", "lebih besar dari", "lebih kecil dari atau sama dengan",
                "lebih besar dari atau sama dengan"),
    "it": Words("minore di", "maggiore di", "minore o uguale a", "maggiore o uguale a"),
    "ja": Words("小なり", "大なり", "小なりイコール", "大なりイコール"),
    "ko": Words("미만", "초과", "이하", "이상"),
    "lt": Words("mažiau nei", "daugiau nei", "mažiau arba lygu", "daugiau arba lygu"),
    "lv": Words("mazāks nekā", "lielāks nekā", "mazāks vai vienāds ar",
                "lielāks vai vienāds ar"),
    "ms": Words("lebih kecil daripada", "lebih besar daripada",
                "lebih kecil daripada atau sama dengan",
                "lebih besar daripada atau sama dengan"),
    "nb": Words("mindre enn", "større enn", "mindre enn eller lik", "større enn eller lik"),
    "nl": Words("kleiner dan", "groter dan", "kleiner dan of gelijk aan",
                "groter dan of gelijk aan"),
    "oc": Words("inferior a", "superior a", "inferior o egal a", "superior o egal a"),
    "pl": Words("mniejsze niż", "większe niż", "nie większe niż", "nie mniejsze niż"),
    "pt": Words("menor que", "maior que", "menor ou igual a", "maior ou igual a"),
    "ro": Words("mai mic decât", "mai mare decât", "mai mic sau egal cu",
                "mai mare sau egal cu"),
    "ru": Words("меньше чем", "больше чем", "не больше чем", "не меньше чем"),
    "sk": Words("menšie ako", "väčšie ako", "menšie alebo rovné", "väčšie alebo rovné"),
    "sl": Words("manjše od", "večje od", "manjše ali enako", "večje ali enako"),
    "sv": Words("mindre än", "större än", "mindre än eller lika med", "större än eller lika med"),
    "sw": Words("chini ya", "zaidi ya", "chini ya au sawa na", "zaidi ya au sawa na"),
    "th": Words("น้อยกว่า", "มากกว่า", "น้อยกว่าหรือเท่ากับ", "มากกว่าหรือเท่ากับ"),
    "tr": Words("küçüktür", "büyüktür", "küçük eşittir", "büyük eşittir"),
    "uk": Words("менше ніж", "більше ніж", "менше або дорівнює", "більше або дорівнює"),
    "vi": Words("nhỏ hơn", "lớn hơn", "nhỏ hơn hoặc bằng", "lớn hơn hoặc bằng"),
    "zh": Words("小于", "大于", "小于等于", "大于等于"),
    "zh-Hant": Words("小於", "大於", "小於等於", "大於等於"),
}

#: Languages whose words follow what is compared with.
AFTER = frozenset({"bn", "eu", "hi", "ko"})

#: Unit words that belong to the number before them ("60 ডিগ্রি"), so that in a language of
#: `AFTER` the comparison word goes after them too.
UNIT_WORDS: dict[str, tuple[str, ...]] = {
    "bn": ("শত", "শো", "টাকা", "ডিগ্রি", "শতাংশ", "মিনিট", "ঘণ্টা", "সেকেন্ড", "বছর", "হাজার",
           "লাখ", "লক্ষ", "কোটি", "মিলিয়ন"),
    "eu": ("ehun", "gradu", "minutu", "ordu", "segundo", "urte", "euro", "mila", "milioi"),
    "hi": ("सौ", "डिग्री", "प्रतिशत", "मिनट", "घंटे", "सेकंड", "साल", "रुपये", "हज़ार", "हजार",
           "लाख", "करोड़", "अरब", "मिलियन"),
    "ko": ("도", "퍼센트", "분", "시간", "초", "세", "살", "원", "만원", "만", "억", "조", "천",
           "백", "천만", "개", "개월", "명", "일", "주", "년", "번", "회"),
}

#: A value written in two parts ("1시간 30분"): the unit that ends the first part, and the units
#: the second may have. Any other number after a value is another quantity.
COMPOUND_UNITS: dict[str, dict[str, tuple[str, ...]]] = {
    "bn": {"বছর": ("মাস",), "ঘণ্টা": ("মিনিট",), "মিনিট": ("সেকেন্ড",), "কোটি": ("লাখ", "লক্ষ"),
           "লাখ": ("হাজার",)},
    "eu": {"urte": ("hilabete",), "ordu": ("minutu",), "minutu": ("segundo",)},
    "hi": {"साल": ("महीने",), "घंटे": ("मिनट",), "घंटा": ("मिनट",), "मिनट": ("सेकंड",),
           "करोड़": ("लाख",), "लाख": ("हज़ार", "हजार")},
    "ko": {"년": ("개월",), "개월": ("일",), "주": ("일",), "일": ("시간",), "시": ("분",),
           "시간": ("분",), "분": ("초",), "조": ("억",), "억": ("만", "천만", "백만"),
           "만": ("천",)},
}

#: Units of more than one character that writing without spaces puts after a number.
UNSPACED_UNITS: tuple[str, ...] = (
    "分钟", "分鐘", "小时", "小時", "个月", "個月", "公里", "公斤", "毫克", "毫升",
    "美元", "港元", "欧元",
    "分間", "時間", "か月", "ヶ月", "ドル", "メートル", "キロ", "パーセント",
    "시간", "퍼센트", "만원", "개월",
    "บาท", "องศา", "นาที", "ชั่วโมง", "เปอร์เซ็นต์",
)

#: A preposition that ends a language's words, and what it makes with the article after it
#: ("supérieur à" + "le" is "supérieur au").
CONTRACTIONS: dict[str, dict[str, dict[str, str]]] = {
    "fr": {"à": {"le": "au", "les": "aux"}},
    "it": {
        "di": {"il": "del", "lo": "dello", "la": "della", "i": "dei", "gli": "degli",
               "le": "delle", "l'": "dell'"},
        "a": {"il": "al", "lo": "allo", "la": "alla", "i": "ai", "gli": "agli", "le": "alle",
              "l'": "all'"},
    },
    "oc": {"a": {"lo": "al", "los": "als"}},
    "pt": {"a": {"o": "ao", "os": "aos", "a": "à", "as": "às"}},
}

#: Units and number words every language may write after a number.
EVERY_UNIT_WORD: tuple[str, ...] = ("million", "billion", "euro", "euros", "dollars")

#: Scripts written without spaces between words: none is added around the words.
UNSPACED = frozenset({"ja", "th", "zh", "zh-Hant"})

_ALIASES = {"no": "nb", "nn": "nb", "iw": "he", "in": "id", "cmn": "zh", "fil": FALLBACK}


def language(lang: object) -> str:
    """The row of `WORDS` for a language tag (`fr-CA`, `zh_TW`, `no`), or `FALLBACK`."""
    if not isinstance(lang, str):
        return FALLBACK
    parts = lang[:35].strip().replace("_", "-").lower().split("-")
    primary = _ALIASES.get(parts[0], parts[0])
    if primary == "zh":
        rest = parts[1:]
        # What follows a singleton ("-x-", "-u-") is private or an extension, never the script.
        single = next((at for at, part in enumerate(rest) if len(part) == 1), len(rest))
        rest = rest[:single]
        by_region = "hans" not in rest and bool({"tw", "hk", "mo"} & set(rest))
        traditional = "hant" in rest or by_region
        return "zh-Hant" if traditional else "zh"
    return primary if primary in WORDS else FALLBACK
