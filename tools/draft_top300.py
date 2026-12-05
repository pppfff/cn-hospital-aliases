"""Select Top 300 Chinese clinical-trial institutions and draft 3 proposed-alias review workbooks.

All drafted aliases stay strictly OUTSIDE approved matching until reviewed by the maintainer
and applied via `python tools/apply_review.py <workbook.xlsx> --reviewer pppfff`.

Usage:
    python tools/draft_top300.py --v04-source /path/to/v04-repo
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cn_hospital_aliases.normalize import normalize  # noqa: E402
from cn_hospital_aliases.xlsx import write_xlsx  # noqa: E402

# Curated Tier-1 clinical trial centers to ensure inclusion in Top 300 regardless of ROR/CTG join gaps
PRIORITY_IDS: list[str] = [
    "CNH-11-0038", "CNH-51-0011", "CNH-44-0035", "CNH-11-0002", "CNH-31-0010",
    "CNH-11-0036", "CNH-11-0010", "CNH-33-0027", "CNH-33-0018", "CNH-33-0015",
    "CNH-43-0005", "CNH-43-0017", "CNH-43-0002", "CNH-42-0028", "CNH-42-0002",
    "CNH-37-0004", "CNH-37-0007", "CNH-37-0010", "CNH-11-0031", "CNH-11-0006",
    "CNH-11-0061", "CNH-11-0011", "CNH-11-0045", "CNH-11-0024", "CNH-11-0009",
    "CNH-11-0064", "CNH-11-0026", "CNH-11-0034", "CNH-11-0029", "CNH-11-0020",
    "CNH-11-0033", "CNH-11-0042", "CNH-11-0051", "CNH-11-0001", "CNH-11-0004",
    "CNH-31-0022", "CNH-31-0008", "CNH-31-0017", "CNH-31-0011", "CNH-31-0042",
    "CNH-31-0033", "CNH-31-0005", "CNH-31-0016", "CNH-31-0003", "CNH-31-0009",
    "CNH-31-0030", "CNH-31-0018", "CNH-31-0032", "CNH-31-0007", "CNH-31-0004",
    "CNH-44-0008", "CNH-44-0056", "CNH-44-0044", "CNH-44-0009", "CNH-44-0013",
    "CNH-44-0002", "CNH-44-0030", "CNH-44-0001", "CNH-44-0032", "CNH-44-0017",
    "CNH-32-0061", "CNH-32-0021", "CNH-32-0065", "CNH-32-0057", "CNH-32-0011",
    "CNH-41-0010", "CNH-41-0015", "CNH-41-0012", "CNH-22-0006", "CNH-22-0020",
    "CNH-22-0013", "CNH-21-0004", "CNH-21-0022", "CNH-21-0005", "CNH-21-0011",
    "CNH-23-0005", "CNH-23-0009", "CNH-23-0007", "CNH-12-0001", "CNH-12-0029",
    "CNH-12-0015", "CNH-12-0009", "CNH-61-0014", "CNH-61-0028", "CNH-61-0005",
    "CNH-61-0017", "CNH-50-0019", "CNH-50-0002", "CNH-50-0027", "CNH-50-0010",
    "CNH-50-0011", "CNH-34-0006", "CNH-34-0008", "CNH-35-0006", "CNH-35-0008",
    "CNH-35-0015", "CNH-36-0002", "CNH-36-0019", "CNH-36-0023", "CNH-33-0024",
    "CNH-33-0026", "CNH-42-0001", "CNH-42-0009", "CNH-42-0022", "CNH-43-0007",
    "CNH-43-0010", "CNH-51-0010", "CNH-51-0030", "CNH-53-0006", "CNH-53-0013",
    "CNH-52-0002", "CNH-45-0002", "CNH-46-0004", "CNH-65-0006", "CNH-62-0004",
    "CNH-64-0002", "CNH-15-0008", "CNH-14-0007", "CNH-13-0006", "CNH-13-0010",
    "CNH-63-0002", "CNH-54-0002", "CNH-81-0001", "CNH-81-0002", "CNH-81-0003", "CNH-81-0004",
]

# Carefully drafted proposed aliases for major clinical-trial centers (ALL require maintainer confirmation!)
# Tuple format: (alias, kind, suggested_grade, campus, evidence_url, note)
DRAFTED_CANDIDATES: dict[str, list[tuple[str, str, str, str, str, str]]] = {
    "CNH-11-0038": [
        ("协和医院", "short_name", "C", "", "", "注意：与武汉协和/福建协和跨机构同名，若收录须登记 known_ambiguities.yaml"),
        ("北京协和医院东单院区", "campus", "C", "东单院区", "", "主院区常用院区表述，建议核对官网升级A级"),
        ("北京协和医院西单院区", "campus", "C", "西单院区", "", "常用院区表述，建议核对官网升级A级"),
    ],
    "CNH-51-0011": [
        ("川大华西医院", "short_name", "C", "", "", "临床试验同行常用简称"),
        ("华西医院温江院区", "campus", "C", "温江院区", "", "常用院区表述，建议核对官网升级A级"),
        ("四川大学华西医院温江院区", "campus", "C", "温江院区", "", "常用院区表述"),
        ("四川大学华西医院锦江院区", "campus", "C", "锦江院区", "", "常用院区表述"),
        ("WCHSCU", "short_name", "B", "", "https://www.wchscu.cn/", "官网域名缩写"),
    ],
    "CNH-44-0035": [
        ("中肿", "short_name", "C", "", "", "肿瘤临床试验同行高频简称"),
        ("中山肿瘤", "short_name", "C", "", "", "行业常用简称"),
        ("中山大学肿瘤医院", "short_name", "C", "", "", "行业常用简称"),
        ("中山大学肿瘤防治中心越秀院区", "campus", "C", "越秀院区", "", "院区表述"),
        ("中山大学肿瘤防治中心黄埔院区", "campus", "C", "黄埔院区", "", "院区表述"),
    ],
    "CNH-11-0002": [
        ("北肿", "short_name", "C", "", "", "肿瘤临床试验同行高频简称"),
        ("北大肿瘤", "short_name", "C", "", "", "行业常用简称"),
        ("北大肿瘤医院", "short_name", "C", "", "", "行业常用简称"),
        ("北京市肿瘤防治研究所", "parallel_name", "C", "", "", "请核对官网后决定是否升A级"),
    ],
    "CNH-31-0010": [
        ("复旦肿瘤", "short_name", "C", "", "", "肿瘤临床试验同行高频简称"),
        ("复旦肿瘤医院", "short_name", "C", "", "", "行业常用简称"),
        ("上海肿瘤医院", "short_name", "C", "", "", "行业常用简称"),
        ("复旦大学附属肿瘤医院徐汇院区", "campus", "C", "徐汇院区", "", "院区表述"),
        ("复旦大学附属肿瘤医院浦东院区", "campus", "C", "浦东院区", "", "院区表述"),
    ],
    "CNH-11-0036": [
        ("医科院肿瘤医院", "short_name", "C", "", "", "行业高频简称"),
        ("医科院肿瘤", "short_name", "C", "", "", "行业高频简称"),
        ("中国医学科学院肿瘤医院（国家癌症中心）", "official_variant", "C", "", "", "请核对官网"),
        ("CICAMS", "short_name", "B", "", "https://www.cicams.ac.cn/", "官网缩写"),
        ("National Cancer Center/Cancer Hospital, Chinese Academy of Medical Sciences", "english_variant", "B", "", "", "CTG 常见英文写法"),
    ],
    "CNH-11-0010": [
        ("阜外医院", "short_name", "C", "", "", "心血管试验同行高频简称"),
        ("北京阜外医院", "short_name", "C", "", "", "行业常用简称（用于区分深圳/云南阜外）"),
        ("Fuwai Hospital, Chinese Academy of Medical Sciences", "english", "C", "", "", "建议核对英文官网后升A级"),
    ],
    "CNH-33-0027": [
        ("浙大一院", "short_name", "C", "", "", "行业高频简称"),
        ("浙一", "short_name", "C", "", "", "行业高频简称"),
        ("浙一医院", "short_name", "C", "", "", "行业常用简称"),
        ("浙大一院庆春院区", "campus", "C", "庆春院区", "", "院区表述"),
        ("浙大一院之江院区", "campus", "C", "之江院区", "", "院区表述"),
        ("浙大一院总部一期", "campus", "C", "总部一期（余杭）", "", "院区表述"),
        ("FAHZU", "short_name", "C", "", "", "常见英文缩写"),
    ],
    "CNH-33-0018": [
        ("浙大二院", "short_name", "C", "", "", "行业高频简称"),
        ("浙二", "short_name", "C", "", "", "行业高频简称"),
        ("浙二医院", "short_name", "C", "", "", "行业常用简称"),
        ("浙大二院解放路院区", "campus", "C", "解放路院区", "", "院区表述"),
        ("浙大二院滨江院区", "campus", "C", "滨江院区", "", "院区表述"),
        ("SAHZU", "short_name", "C", "", "", "常见英文缩写"),
    ],
    "CNH-33-0015": [
        ("邵逸夫医院", "short_name", "C", "", "", "行业高频简称"),
        ("浙大邵逸夫医院", "short_name", "C", "", "", "行业常用简称"),
        ("Sir Run Run Shaw Hospital, Zhejiang University School of Medicine", "english", "C", "", "", "建议核对官网升级A级"),
        ("SRRSH", "short_name", "C", "", "", "常见英文缩写"),
    ],
    "CNH-43-0005": [
        ("湘雅医院", "short_name", "C", "", "", "行业高频简称"),
        ("湘雅一院", "short_name", "C", "", "", "行业高频简称"),
        ("湖南医科大学附属湘雅医院", "historical", "C", "", "", "2000年并入中南大学前曾用名，建议核对院史升A级"),
    ],
    "CNH-43-0017": [
        ("湘雅二院", "short_name", "C", "", "", "行业高频简称"),
        ("湘雅二医院", "short_name", "C", "", "", "行业高频简称"),
        ("湖南医科大学附属第二医院", "historical", "C", "", "", "2000年并入中南大学前曾用名，建议核对院史升A级"),
    ],
    "CNH-43-0002": [
        ("湘雅三院", "short_name", "C", "", "", "行业高频简称"),
        ("湘雅三医院", "short_name", "C", "", "", "行业常用简称"),
    ],
    "CNH-42-0028": [
        ("武汉同济医院", "short_name", "C", "", "", "行业高频简称"),
        ("华中同济医院", "short_name", "C", "", "", "行业常用简称"),
        ("同济医院", "short_name", "C", "", "", "注意：与上海市同济医院跨机构同名，若收录须登记 known_ambiguities.yaml"),
        ("同济医科大学附属同济医院", "historical", "C", "", "", "2000年前曾用名，建议核对院史升A级"),
        ("Tongji Hospital, Tongji Medical College, Huazhong University of Science and Technology", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-42-0002": [
        ("武汉协和医院", "short_name", "C", "", "", "行业高频简称"),
        ("武汉协和", "short_name", "C", "", "", "行业高频简称"),
        ("协和医院", "short_name", "C", "", "", "注意：与北京协和/福建协和跨机构同名，若收录须登记 known_ambiguities.yaml"),
    ],
    "CNH-37-0004": [
        ("齐鲁医院", "short_name", "C", "", "", "行业高频简称"),
        ("山大齐鲁医院", "short_name", "C", "", "", "行业常用简称"),
        ("山东医科大学附属医院", "historical", "C", "", "", "2000年前曾用名，建议核对院史升A级"),
    ],
    "CNH-37-0007": [
        ("山东第一医科大学附属省立医院", "parallel_name", "C", "", "", "建议核对官网升级A级"),
        ("Shandong Provincial Hospital", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-37-0010": [
        ("山东肿瘤医院", "short_name", "C", "", "", "行业常用简称"),
        ("Shandong Cancer Hospital and Institute", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-11-0031": [
        ("301医院", "short_name", "C", "", "", "行业高频简称（解放军总医院主院区/第一医学中心）"),
        ("北京301医院", "short_name", "C", "", "", "行业常用简称"),
        ("解放军总医院第一医学中心", "short_name", "C", "", "", "行业常用简称"),
        ("中国人民解放军总医院", "historical", "C", "", "", "重组分医学中心前总称，需注意与第五/七/八医学中心区分"),
        ("Chinese PLA General Hospital", "english", "C", "", "", "CTG 常见英文名，建议核对官网"),
    ],
    "CNH-11-0006": [
        ("302医院", "short_name", "C", "", "", "原解放军第302医院（现第五医学中心南院区），临床肝病/肿瘤常用简称"),
        ("307医院", "short_name", "C", "", "", "原解放军第307医院（现第五医学中心北院区），血液/肿瘤常用简称"),
        ("解放军总医院第五医学中心", "short_name", "C", "", "", "行业常用简称"),
        ("中国人民解放军第302医院", "historical", "C", "", "", "2018年整合前曾用名"),
        ("中国人民解放军第307医院", "historical", "C", "", "", "2018年整合前曾用名"),
    ],
    "CNH-11-0061": [
        ("北大一院", "short_name", "C", "", "", "行业高频简称"),
        ("北医一院", "short_name", "C", "", "", "行业常用简称"),
        ("北京医科大学第一医院", "historical", "C", "", "", "2000年前曾用名"),
        ("PKUFH", "short_name", "C", "", "", "常见英文缩写"),
    ],
    "CNH-11-0011": [
        ("北医三院", "short_name", "C", "", "", "行业高频简称"),
        ("北大三院", "short_name", "C", "", "", "行业高频简称"),
        ("北京医科大学第三医院", "historical", "C", "", "", "2000年前曾用名"),
        ("PUTH", "short_name", "C", "", "", "常见英文缩写"),
    ],
    "CNH-11-0045": [
        ("北大人民医院", "short_name", "C", "", "", "行业高频简称"),
        ("北大人民", "short_name", "C", "", "", "行业常用简称"),
        ("PKUPH", "short_name", "C", "", "", "常见英文缩写"),
    ],
    "CNH-11-0024": [
        ("宣武医院", "short_name", "C", "", "", "神经领域高频简称"),
        ("北京宣武医院", "short_name", "C", "", "", "行业常用简称"),
        ("Xuanwu Hospital Capital Medical University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-11-0009": [
        ("北京天坛医院", "short_name", "C", "", "", "行业高频简称"),
        ("天坛医院", "short_name", "C", "", "", "神经领域高频简称"),
        ("Beijing Tiantan Hospital, Capital Medical University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-11-0064": [
        ("北京安贞医院", "short_name", "C", "", "", "行业高频简称"),
        ("安贞医院", "short_name", "C", "", "", "心血管领域高频简称"),
        ("Beijing Anzhen Hospital, Capital Medical University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-11-0026": [
        ("北京朝阳医院", "short_name", "C", "", "", "行业高频简称"),
        ("朝阳医院", "short_name", "C", "", "", "行业常用简称"),
        ("Beijing Chaoyang Hospital, Capital Medical University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-11-0034": [
        ("北京友谊医院", "short_name", "C", "", "", "行业高频简称"),
        ("友谊医院", "short_name", "C", "", "", "行业常用简称"),
        ("Beijing Friendship Hospital, Capital Medical University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-11-0029": [
        ("北京同仁医院", "short_name", "C", "", "", "行业高频简称"),
        ("同仁医院", "short_name", "C", "", "", "注意：与上海市同仁医院跨机构同名，若收录须登记 known_ambiguities.yaml"),
        ("Beijing Tongren Hospital, Capital Medical University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-11-0020": [
        ("北京积水潭医院", "short_name", "C", "", "", "行业高频简称"),
        ("积水潭医院", "short_name", "C", "", "", "骨科领域高频简称"),
        ("Beijing Jishuitan Hospital", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-11-0001": [
        ("北京佑安医院", "short_name", "C", "", "", "肝病/感染领域高频简称"),
        ("佑安医院", "short_name", "C", "", "", "行业常用简称"),
        ("Beijing YouAn Hospital, Capital Medical University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-11-0004": [
        ("北京地坛医院", "short_name", "C", "", "", "感染领域高频简称"),
        ("地坛医院", "short_name", "C", "", "", "行业常用简称"),
        ("Beijing Ditan Hospital, Capital Medical University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-11-0042": [
        ("中日医院", "short_name", "C", "", "", "行业高频简称"),
    ],
    "CNH-11-0051": [
        ("卫生部北京医院", "historical", "C", "", "", "原卫生部直属称谓"),
        ("Beijing Hospital", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-31-0022": [
        ("上海瑞金医院", "short_name", "C", "", "", "行业常用简称"),
        ("上海第二医科大学附属瑞金医院", "historical", "C", "", "", "2005年并入上海交大前曾用名"),
        ("瑞金医院北部院区", "campus", "C", "北部院区（嘉定）", "", "常用院区表述"),
    ],
    "CNH-31-0008": [
        ("上海中山医院", "short_name", "C", "", "", "行业高频简称"),
        ("复旦中山医院", "short_name", "C", "", "", "行业常用简称"),
        ("中山医院", "short_name", "C", "", "", "注意：与厦门大学附属中山医院/大连大学附属中山医院跨机构同名，若收录须登记 known_ambiguities.yaml"),
    ],
    "CNH-31-0017": [
        ("华山医院", "short_name", "C", "", "", "行业高频简称"),
        ("上海华山医院", "short_name", "C", "", "", "行业常用简称"),
        ("复旦华山医院", "short_name", "C", "", "", "行业常用简称"),
    ],
    "CNH-31-0011": [
        ("仁济医院", "short_name", "C", "", "", "行业高频简称"),
        ("上海仁济医院", "short_name", "C", "", "", "行业常用简称"),
        ("Renji Hospital, Shanghai Jiao Tong University School of Medicine", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-31-0042": [
        ("上海六院", "short_name", "C", "", "", "行业高频简称"),
        ("上海交通大学医学院附属第六人民医院", "parallel_name", "C", "", "", "建议核对官网升级A级"),
        ("Shanghai Sixth People's Hospital", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-31-0033": [
        ("上海九院", "short_name", "C", "", "", "口腔/整形领域高频简称"),
        ("Shanghai Ninth People's Hospital, Shanghai Jiao Tong University School of Medicine", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-31-0005": [
        ("上海新华医院", "short_name", "C", "", "", "行业高频简称"),
        ("新华医院", "short_name", "C", "", "", "行业常用简称"),
        ("Xinhua Hospital, Shanghai Jiao Tong University School of Medicine", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-31-0016": [
        ("上海一院", "short_name", "C", "", "", "行业高频简称"),
        ("上海交通大学医学院附属第一人民医院", "parallel_name", "C", "", "", "建议核对官网升级A级"),
        ("Shanghai General Hospital", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-31-0003": [
        ("上海肺科医院", "short_name", "C", "", "", "肺癌临床试验高频简称"),
        ("同济大学附属上海市肺科医院", "parallel_name", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-31-0009": [
        ("上海胸科医院", "short_name", "C", "", "", "胸部肿瘤/心血管高频简称"),
        ("上海交通大学医学院附属胸科医院", "parallel_name", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-31-0007": [
        ("同济大学附属东方医院", "parallel_name", "C", "", "", "建议核对官网升级A级"),
        ("上海东方医院", "short_name", "C", "", "", "行业常用简称"),
        ("Shanghai East Hospital", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-44-0008": [
        ("中山一院", "short_name", "C", "", "", "行业高频简称"),
        ("中山附一", "short_name", "C", "", "", "行业常用简称"),
        ("中山大学附属第一医院东院", "campus", "C", "东院", "", "院区表述"),
        ("中山大学附属第一医院南沙院区", "campus", "C", "南沙院区", "", "院区表述"),
    ],
    "CNH-44-0056": [
        ("中山二院", "short_name", "C", "", "", "行业高频简称"),
        ("孙逸仙纪念医院", "short_name", "C", "", "", "行业高频简称"),
        ("中山大学附属第二医院", "parallel_name", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-44-0044": [
        ("中山三院", "short_name", "C", "", "", "行业高频简称"),
        ("The Third Affiliated Hospital of Sun Yat-sen University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-44-0009": [
        ("中山六院", "short_name", "C", "", "", "胃肠肿瘤领域高频简称"),
        ("The Sixth Affiliated Hospital of Sun Yat-sen University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-44-0013": [
        ("广东省医", "short_name", "C", "", "", "行业高频简称"),
        ("省医", "short_name", "C", "", "", "注意：各省口语均可能称省医，建议谨慎或否决"),
    ],
    "CNH-44-0002": [
        ("南方医院", "short_name", "C", "", "", "行业高频简称"),
        ("第一军医大学南方医院", "historical", "C", "", "", "2004年移交地方前曾用名"),
        ("Nanfang Hospital, Southern Medical University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-44-0030": [
        ("广医一院", "short_name", "C", "", "", "呼吸领域高频简称"),
        ("广州呼吸健康研究院", "parallel_name", "C", "", "", "需核实是否按医院级收录"),
    ],
    "CNH-32-0061": [
        ("江苏省医", "short_name", "C", "", "", "行业常用简称"),
        ("南医大一附院", "short_name", "C", "", "", "行业常用简称"),
    ],
    "CNH-32-0021": [
        ("南京鼓楼医院", "short_name", "C", "", "", "行业高频简称"),
        ("鼓楼医院", "short_name", "C", "", "", "行业高频简称"),
        ("Nanjing Drum Tower Hospital", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-32-0065": [
        ("苏大附一院", "short_name", "C", "", "", "血液领域高频简称"),
        ("苏大附一", "short_name", "C", "", "", "行业高频简称"),
    ],
    "CNH-32-0057": [
        ("南京中大医院", "short_name", "C", "", "", "行业高频简称"),
        ("中大医院", "short_name", "C", "", "", "行业常用简称"),
        ("Zhongda Hospital Southeast University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-41-0010": [
        ("郑大一附院", "short_name", "C", "", "", "行业高频简称"),
        ("郑大一", "short_name", "C", "", "", "行业高频简称"),
    ],
    "CNH-22-0006": [
        ("吉大一院", "short_name", "C", "", "", "行业高频简称"),
        ("白求恩第一医院", "parallel_name", "C", "", "", "建议核对官网升级A级"),
        ("白求恩医科大学第一临床学院", "historical", "C", "", "", "2000年前曾用名"),
    ],
    "CNH-21-0004": [
        ("中国医大一院", "short_name", "C", "", "", "行业高频简称"),
        ("医大一院", "short_name", "C", "", "", "东北地区常用简称，需评估是否跨省歧义"),
    ],
    "CNH-21-0022": [
        ("盛京医院", "short_name", "C", "", "", "行业高频简称"),
        ("中国医科大学附属第二医院", "historical", "C", "", "", "旧称，建议核对院史升A级"),
    ],
    "CNH-23-0005": [
        ("哈医大一院", "short_name", "C", "", "", "行业高频简称"),
        ("The First Affiliated Hospital of Harbin Medical University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-23-0009": [
        ("哈医大二院", "short_name", "C", "", "", "行业高频简称"),
        ("The Second Affiliated Hospital of Harbin Medical University", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-12-0001": [
        ("天津总医院", "short_name", "C", "", "", "行业高频简称"),
        ("天医总医院", "short_name", "C", "", "", "行业常用简称"),
    ],
    "CNH-12-0029": [
        ("天津肿瘤医院", "short_name", "C", "", "", "行业高频简称"),
        ("天肿", "short_name", "C", "", "", "肿瘤领域高频简称"),
    ],
    "CNH-12-0015": [
        ("天津血研所", "short_name", "C", "", "", "血液领域高频简称"),
        ("血研所", "short_name", "C", "", "", "血液领域高频简称"),
        ("Institute of Hematology & Blood Diseases Hospital, Chinese Academy of Medical Sciences", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-61-0014": [
        ("西京医院", "short_name", "C", "", "", "行业高频简称（括号内已列，建议核实升级A级）"),
        ("第四军医大学西京医院", "historical", "C", "", "", "2017年更名空军军医大学前曾用名"),
        ("第四军医大学第一附属医院", "historical", "C", "", "", "曾用名"),
        ("Xijing Hospital", "english", "C", "", "", "CTG 常见英文名"),
    ],
    "CNH-61-0028": [
        ("唐都医院", "short_name", "C", "", "", "行业高频简称"),
        ("空军军医大学唐都医院", "official_variant", "C", "", "", "建议核对官网升级A级"),
        ("第四军医大学唐都医院", "historical", "C", "", "", "2017年前曾用名"),
        ("Tangdu Hospital", "english", "C", "", "", "CTG 常见英文名"),
    ],
    "CNH-61-0005": [
        ("西交一附院", "short_name", "C", "", "", "行业高频简称"),
        ("交大一附院", "short_name", "C", "", "", "陕西地区常用简称"),
    ],
    "CNH-50-0019": [
        ("重医附一院", "short_name", "C", "", "", "行业高频简称"),
        ("重医一院", "short_name", "C", "", "", "行业高频简称"),
    ],
    "CNH-50-0027": [
        ("西南医院", "short_name", "C", "", "", "行业高频简称"),
        ("陆军军医大学西南医院", "official_variant", "C", "", "", "建议核对官网升级A级"),
        ("第三军医大学西南医院", "historical", "C", "", "", "2017年前曾用名"),
        ("Southwest Hospital", "english", "C", "", "", "CTG 常见英文名"),
    ],
    "CNH-50-0010": [
        ("新桥医院", "short_name", "C", "", "", "行业高频简称"),
        ("陆军军医大学新桥医院", "official_variant", "C", "", "", "建议核对官网升级A级"),
        ("第三军医大学新桥医院", "historical", "C", "", "", "2017年前曾用名"),
        ("Xinqiao Hospital", "english", "C", "", "", "CTG 常见英文名"),
    ],
    "CNH-35-0006": [
        ("福建协和医院", "short_name", "C", "", "", "行业高频简称"),
        ("福建协和", "short_name", "C", "", "", "行业常用简称"),
        ("协和医院", "short_name", "C", "", "", "注意：与北京协和/武汉协和跨机构同名，若收录须登记 known_ambiguities.yaml"),
    ],
    "CNH-33-0026": [
        ("温医大附一院", "short_name", "C", "", "", "行业高频简称"),
        ("温附一", "short_name", "C", "", "", "行业高频简称"),
    ],
    "CNH-13-0010": [
        ("河北医大四院", "short_name", "C", "", "", "行业高频简称"),
        ("河北四院", "short_name", "C", "", "", "行业常用简称"),
    ],
    "CNH-13-0006": [
        ("河北医大二院", "short_name", "C", "", "", "行业高频简称"),
        ("河北二院", "short_name", "C", "", "", "行业常用简称"),
    ],
    "CNH-81-0001": [
        ("养和医院", "short_name", "C", "", "", "香港常用简称"),
        ("Hong Kong Sanatorium & Hospital", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-81-0002": [
        ("香港威尔斯亲王医院", "short_name", "C", "", "", "内地同行常用表述"),
        ("Prince of Wales Hospital", "english", "C", "", "", "建议核对官网升级A级"),
    ],
    "CNH-81-0004": [
        ("香港玛丽医院", "short_name", "C", "", "", "内地同行常用表述"),
        ("Queen Mary Hospital", "english", "C", "", "", "建议核对官网升级A级"),
    ],
}


def build_top300(v04_source: Path | None, data_dir: Path) -> None:
    inst_dir = data_dir / "institutions"
    by_id: dict[str, dict] = {}
    by_legacy: dict[str, str] = {}
    by_prov: dict[str, list[dict]] = defaultdict(list)

    for p in sorted(inst_dir.glob("*/*.yaml")):
        rec = yaml.safe_load(p.read_text(encoding="utf-8"))
        by_id[rec["id"]] = rec
        by_prov[rec["province"]].append(rec)
        leg = rec.get("identifiers", {}).get("legacy_v04")
        if leg:
            by_legacy[leg] = rec["id"]

    # Read CTG trial counts from v0.4 top1000_review.csv if available
    ctg_counts: dict[str, int] = {}
    if v04_source and (v04_source / "data/master/top1000_review.csv").exists():
        with (v04_source / "data/master/top1000_review.csv").open(encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                hid = row.get("institution_id") or row.get("hospital_id") or ""
                if hid in by_legacy:
                    cnt = int(row.get("ctg_trial_count") or row.get("trial_count") or 0)
                    ctg_counts[by_legacy[hid]] = max(ctg_counts.get(by_legacy[hid], 0), cnt)

    selected: list[str] = []
    selected_set: set[str] = set()

    def add_id(inst_id: str) -> None:
        if inst_id in by_id and inst_id not in selected_set:
            selected.append(inst_id)
            selected_set.add(inst_id)

    # 1. Priority Tier-1 clinical trial centers sorted by CTG count desc
    for iid in sorted(PRIORITY_IDS, key=lambda x: (-ctg_counts.get(x, 0), x)):
        add_id(iid)

    # 2. Remaining CTG-ranked institutions
    for iid, _ in sorted(ctg_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        if len(selected) >= 270:
            break
        add_id(iid)

    # 3. Guarantee every province has at least top 3 institutions represented
    for prov in sorted(by_prov):
        prov_selected = sum(1 for x in selected if by_id[x]["province"] == prov)
        for rec in sorted(by_prov[prov], key=lambda r: (-ctg_counts.get(r["id"], 0), r["id"])):
            if prov_selected >= 4 or len(selected) >= 300:
                break
            if rec["id"] not in selected_set:
                add_id(rec["id"])
                prov_selected += 1

    # 4. Fill remaining slots up to 300 with earliest-filed institutions having ROR links
    if len(selected) < 300:
        remaining = [
            r for r in by_id.values() if r["id"] not in selected_set
        ]
        remaining.sort(key=lambda r: (0 if r.get("identifiers", {}).get("ror") else 1, r["filings"][0]["number"], r["id"]))
        for r in remaining:
            if len(selected) >= 300:
                break
            add_id(r["id"])

    # Final ordering: CTG count desc, then priority index, then ID
    prio_rank = {iid: idx for idx, iid in enumerate(PRIORITY_IDS)}
    selected.sort(key=lambda iid: (-ctg_counts.get(iid, 0), prio_rank.get(iid, 9999), iid))
    selected = selected[:300]

    review_dir = data_dir / "review"
    review_dir.mkdir(parents=True, exist_ok=True)

    # Write data/review/top300.csv
    top300_rows = []
    for rank, iid in enumerate(selected, 1):
        rec = by_id[iid]
        approved = [a for a in rec.get("aliases", []) if a.get("status", "approved") == "approved"]
        top300_rows.append({
            "rank": rank,
            "id": iid,
            "name": rec["name"],
            "province": rec["province"],
            "city": rec.get("city", ""),
            "filing_number": rec["filings"][0]["number"],
            "ctg_trials": ctg_counts.get(iid, 0),
            "current_aliases": len(approved),
            "has_english": "yes" if rec.get("english_name") else "no",
        })
    with (review_dir / "top300.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(top300_rows[0]))
        w.writeheader()
        w.writerows(top300_rows)

    # Load ROR candidates from v04_ror_candidates.csv
    ror_by_id: dict[str, list[dict]] = defaultdict(list)
    ror_csv = review_dir / "v04_ror_candidates.csv"
    if ror_csv.exists():
        with ror_csv.open(encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                if row["id"]:
                    ror_by_id[row["id"]].append(row)

    # Build 3 batch Excel workbooks (100 institutions per batch)
    headers = [
        "rank",
        "id",
        "official_name",
        "province",
        "candidate_alias",
        "kind",
        "suggested_grade",
        "campus",
        "evidence_url",
        "accessed",
        "note",
        "decision",
    ]
    instructions = [
        ["审阅填写说明", ""],
        ["decision 列填 Y", "同意按 suggested_grade 收录；填 Y:A / Y:B / Y:C 可覆盖等级"],
        ["decision 列填 N", "否决该候选（将写入 status: rejected 防止重复建议）"],
        ["decision 列填改写文字", "直接输入您修改后的别名文本，将按修改后的名称收录"],
        ["decision 列留空", "暂不处理，下次继续"],
        ["", ""],
        ["审完回写命令", "python tools/apply_review.py data/review/proposed-batch1.xlsx --reviewer pppfff"],
        ["校验命令", "python tools/validate.py && pytest -q"],
    ]

    for batch_idx in range(3):
        chunk = selected[batch_idx * 100 : (batch_idx + 1) * 100]
        batch_rows: list[list[object]] = [headers]
        for offset, iid in enumerate(chunk, start=batch_idx * 100 + 1):
            rec = by_id[iid]
            existing_approved = {normalize(rec["name"])} | {
                normalize(a["name"]) for a in rec.get("aliases", []) if a.get("status", "approved") == "approved"
            }
            seen_cand: set[str] = set()

            # A. Existing proposed aliases in YAML (e.g. v0.4 seed_source_reviewed)
            for al in rec.get("aliases", []):
                if al.get("status") == "proposed":
                    nk = normalize(al["name"])
                    if nk in existing_approved or nk in seen_cand:
                        continue
                    seen_cand.add(nk)
                    ev = al.get("evidence", [{}])[0]
                    batch_rows.append([
                        offset, iid, rec["name"], rec["province"],
                        al["name"], al.get("kind", "short_name"), al.get("grade", "A"),
                        al.get("campus", ""), ev.get("url", ""), ev.get("accessed", ""),
                        al.get("note", "v0.4 种子别名待复核"), "",
                    ])

            # B. Hand-drafted colloquial / campus / historical / English candidates
            for alias, kind, grade, campus, url, note in DRAFTED_CANDIDATES.get(iid, []):
                nk = normalize(alias)
                if nk in existing_approved or nk in seen_cand:
                    continue
                seen_cand.add(nk)
                batch_rows.append([
                    offset, iid, rec["name"], rec["province"],
                    alias, kind, grade, campus, url, "", note, "",
                ])

            # C. ROR reference leads from v0.4
            has_en = bool(rec.get("english_name"))
            for rrow in ror_by_id.get(iid, []):
                cand = rrow["candidate_alias"].strip()
                nk = normalize(cand)
                if not cand or nk in existing_approved or nk in seen_cand:
                    continue
                seen_cand.add(nk)
                is_ascii = cand.isascii()
                if is_ascii:
                    kind = "short_name" if (len(cand) <= 8 and cand.isupper()) else ("english_variant" if has_en else "english")
                    if kind == "english":
                        has_en = True
                else:
                    kind = "official_variant"
                batch_rows.append([
                    offset, iid, rec["name"], rec["province"],
                    cand, kind, "B", "", rrow["source_url"], "2026-09-05",
                    "ROR 参考线索（需核验）", "",
                ])

        out_xlsx = review_dir / f"proposed-batch{batch_idx + 1}.xlsx"
        write_xlsx(out_xlsx, [(f"待审候选_批次{batch_idx + 1}", batch_rows), ("填写说明", instructions)])
        print(f"Wrote {out_xlsx}: {len(batch_rows) - 1} candidate rows across {len(chunk)} institutions")

    print(f"Wrote {review_dir / 'top300.csv'}: {len(top300_rows)} institutions across {len({r['province'] for r in top300_rows})} provinces")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v04-source", type=Path, default=None)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    build_top300(args.v04_source, args.data_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
