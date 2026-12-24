"""Conservative name normalization and Chinese/English location matching."""

from __future__ import annotations

import re
import unicodedata

from .t2s import t2s

_PUNCT = re.compile(r"[\s\u3000,，。.;；:：'\"“”‘’`·•・_\-—–/\\()（）\[\]【】{}、]+")
_LEADING_THE = re.compile(r"^\s*the\s+", re.IGNORECASE)
_EN_PROV_SUFFIX = re.compile(
    r"\b(province|municipality|autonomous\s+region|special\s+administrative\s+region|sar)\b",
    re.IGNORECASE,
)
_EN_CITY_SUFFIX = re.compile(r"\b(city|municipality)\b", re.IGNORECASE)

# GB/T 2260 2-digit provincial codes -> canonical Chinese full name
PROVINCE_BY_CODE: dict[str, str] = {
    "11": "北京市",
    "12": "天津市",
    "13": "河北省",
    "14": "山西省",
    "15": "内蒙古自治区",
    "21": "辽宁省",
    "22": "吉林省",
    "23": "黑龙江省",
    "31": "上海市",
    "32": "江苏省",
    "33": "浙江省",
    "34": "安徽省",
    "35": "福建省",
    "36": "江西省",
    "37": "山东省",
    "41": "河南省",
    "42": "湖北省",
    "43": "湖南省",
    "44": "广东省",
    "45": "广西壮族自治区",
    "46": "海南省",
    "50": "重庆市",
    "51": "四川省",
    "52": "贵州省",
    "53": "云南省",
    "54": "西藏自治区",
    "61": "陕西省",
    "62": "甘肃省",
    "63": "青海省",
    "64": "宁夏回族自治区",
    "65": "新疆维吾尔自治区",
    "71": "台湾省",
    "81": "香港特别行政区",
    "82": "澳门特别行政区",
}

_PROVINCE_ALIASES: dict[str, list[str]] = {
    "11": ["北京市", "北京", "beijing", "bj"],
    "12": ["天津市", "天津", "tianjin", "tj"],
    "13": ["河北省", "河北", "hebei", "he"],
    "14": ["山西省", "山西", "shanxi", "sx"],
    "15": ["内蒙古自治区", "内蒙古", "内蒙", "innermongolia", "neimongol", "neimenggu", "nm"],
    "21": ["辽宁省", "辽宁", "liaoning", "ln"],
    "22": ["吉林省", "吉林", "jilin", "jl"],
    "23": ["黑龙江省", "黑龙江", "heilongjiang", "hl"],
    "31": ["上海市", "上海", "shanghai", "sh"],
    "32": ["江苏省", "江苏", "jiangsu", "js"],
    "33": ["浙江省", "浙江", "zhejiang", "zj"],
    "34": ["安徽省", "安徽", "anhui", "ah"],
    "35": ["福建省", "福建", "fujian", "fj"],
    "36": ["江西省", "江西", "jiangxi", "jx"],
    "37": ["山东省", "山东", "shandong", "sd"],
    "41": ["河南省", "河南", "henan", "ha"],
    "42": ["湖北省", "湖北", "hubei", "hb"],
    "43": ["湖南省", "湖南", "hunan", "hn"],
    "44": ["广东省", "广东", "guangdong", "gd"],
    "45": ["广西壮族自治区", "广西", "guangxi", "gx"],
    "46": ["海南省", "海南", "hainan", "hi"],
    "50": ["重庆市", "重庆", "chongqing", "cq"],
    "51": ["四川省", "四川", "sichuan", "sc"],
    "52": ["贵州省", "贵州", "guizhou", "gz"],
    "53": ["云南省", "云南", "yunnan", "yn"],
    "54": ["西藏自治区", "西藏", "tibet", "xizang", "xz"],
    "61": ["陕西省", "陕西", "shaanxi", "sn"],
    "62": ["甘肃省", "甘肃", "gansu", "gs"],
    "63": ["青海省", "青海", "qinghai", "qh"],
    "64": ["宁夏回族自治区", "宁夏", "ningxia", "nx"],
    "65": ["新疆维吾尔自治区", "新疆", "xinjiang", "xj"],
    "71": ["台湾省", "台湾", "中国台湾", "taiwan", "tw"],
    "81": ["香港特别行政区", "中国香港", "香港", "hongkong", "hk"],
    "82": ["澳门特别行政区", "中国澳门", "澳门", "macau", "macao", "mo"],
}

# Common bilingual city equivalences for clinical-trial location filtering
_CITY_EN_TO_ZH: dict[str, str] = {
    "beijing": "北京",
    "peking": "北京",
    "tianjin": "天津",
    "shanghai": "上海",
    "chongqing": "重庆",
    "guangzhou": "广州",
    "canton": "广州",
    "shenzhen": "深圳",
    "chengdu": "成都",
    "changsha": "长沙",
    "wuhan": "武汉",
    "hangzhou": "杭州",
    "nanjing": "南京",
    "xian": "西安",
    "shenyang": "沈阳",
    "harbin": "哈尔滨",
    "xiamen": "厦门",
    "jinan": "济南",
    "qingdao": "青岛",
    "zhengzhou": "郑州",
    "hefei": "合肥",
    "nanchang": "南昌",
    "kunming": "昆明",
    "guiyang": "贵阳",
    "nanning": "南宁",
    "haikou": "海口",
    "taiyuan": "太原",
    "shijiazhuang": "石家庄",
    "changchun": "长春",
    "hohhot": "呼和浩特",
    "lanzhou": "兰州",
    "xining": "西宁",
    "yinchuan": "银川",
    "urumqi": "乌鲁木齐",
    "lhasa": "拉萨",
    "ningbo": "宁波",
    "wuxi": "无锡",
    "dalian": "大连",
    "wenzhou": "温州",
    "xuzhou": "徐州",
    "nantong": "南通",
    "changzhou": "常州",
    "cangzhou": "沧州",
    "foshan": "佛山",
    "dongguan": "东莞",
    "zhuhai": "珠海",
    "zhongshan": "中山",
    "shantou": "汕头",
    "yantai": "烟台",
    "weifang": "潍坊",
    "luoyang": "洛阳",
    "baoding": "保定",
    "tangshan": "唐山",
    "quanzhou": "泉州",
    "jiaxing": "嘉兴",
    "shaoxing": "绍兴",
    "jinhua": "金华",
    "wuhu": "芜湖",
    "bengbu": "蚌埠",
    "yichang": "宜昌",
    "xiangyang": "襄阳",
    "zhuzhou": "株洲",
    "hengyang": "衡阳",
    "mianyang": "绵阳",
    "luzhou": "泸州",
    "zunyi": "遵义",
    "guilin": "桂林",
    "liuzhou": "柳州",
    "sanya": "三亚",
    "hongkong": "香港",
    "macau": "澳门",
    "macao": "澳门",
}


def normalize(name: str) -> str:
    """Return a conservative comparison key for a hospital name.

    Normalizes Unicode width (NFKC), Latin case, Traditional->Simplified Chinese,
    presentation punctuation/whitespace, and English leading 'the '.
    Semantic institutional words and administrative prefixes are preserved.
    """
    if not isinstance(name, str):
        raise TypeError("hospital name must be a string")
    s = unicodedata.normalize("NFKC", name).casefold()
    s = t2s(s)
    s = _LEADING_THE.sub("", s)
    return _PUNCT.sub("", s)


# Build province lookup after normalize is defined
_PROVINCE_LOOKUP: dict[str, str] = {}
for _code, _names in _PROVINCE_ALIASES.items():
    _PROVINCE_LOOKUP[_code] = _code
    for _n in _names:
        _PROVINCE_LOOKUP[normalize(_n)] = _code


def province_code(value: str | None) -> str:
    """Map a Chinese or English province string to its 2-digit GB/T 2260 code.

    Returns empty string if empty or unrecognized.
    """
    if not value:
        return ""
    cleaned = _EN_PROV_SUFFIX.sub("", value.strip())
    key = normalize(cleaned)
    return _PROVINCE_LOOKUP.get(key, "")


# Pinyin without tones cannot distinguish these prefectures.
_CITY_BY_PROVINCE = {
    "taizhou": {"32": "泰州", "33": "台州"},
    "suzhou": {"32": "苏州", "34": "宿州"},
    "fuzhou": {"35": "福州", "36": "抚州"},
}


def normalize_city(value: str | None, *, province: str | None = None) -> str:
    """Normalize a Chinese or English city string for location filtering."""
    if not value:
        return ""
    cleaned = _EN_CITY_SUFFIX.sub("", value.strip())
    key = normalize(cleaned)
    if key in _CITY_BY_PROVINCE:
        return _CITY_BY_PROVINCE[key].get(province_code(province), "")
    if key in _CITY_EN_TO_ZH:
        return _CITY_EN_TO_ZH[key]
    if key.isascii():
        return ""  # Unsupported romanization is unknown, not a proven conflict.
    for suffix in ("市", "地区", "自治州", "盟"):
        if len(key) > len(suffix) + 1 and key.endswith(suffix):
            key = key[: -len(suffix)]
            break
    return key
