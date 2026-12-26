from __future__ import annotations

import re

BRACKETS = re.compile(r"【([^【】\r\n]{1,50})】")

ECONOMIC = re.compile(
    r"期限|日数|天数|时限|小时数|月数|年限|比例|费率|利率|百分比|次数|计费标准|逾期.{1,8}标准|时间上限"
)

UNIT = re.compile(
    r"^\s*(?:[%％]|个?工作日|个?日历日|个月|小时|分钟|天|日|周|年|次)(?!期|本|常|志|用|历|后另计)"
)


def missing_numeric_slots(paragraphs):
    locations = set()
    for pid, text in paragraphs.items():
        for match in BRACKETS.finditer(text):
            label = match[1].strip()
            if (
                re.fullmatch(r"[\u4e00-\u9fff]{2,30}", label)
                and ECONOMIC.search(label)
                and UNIT.match(text[match.end() :])
            ):
                locations.add(pid)
                break
    return locations
