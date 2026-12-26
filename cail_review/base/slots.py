from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class SlotSpec:
    id: str
    zh: str
    clause_kinds: tuple[str, ...]
    families: tuple[str, ...] = ("*",)  # "*" = 所有族
    necessity: str = "core"  # core / conditional / optional
    anchors: tuple[str, ...] = ()  # 条款内定位该信息项的锚词
    labels: tuple[str, ...] = ()  # 信息块标签（用于“标签后无值=空白”判定）
    value_patterns: tuple[str, ...] = ()  # 具体值的正则
    extra_markers: tuple[str, ...] = ()  # 该槽位特有的强 vague 标志
    soft_markers: tuple[str, ...] = ()  # 弱标志 → verdict=weak（默认不报）
    trigger: tuple[str, ...] = ()  # conditional 槽位的启用条件正则
    coverage_keys: tuple[str, ...] = ()  # R1 全文检索用的锚（默认同 anchors）
    boundary: tuple[str, ...] = ()  # 该槽位适用的边界规则（默认自动加 R1/R2）
    note: str = ""

    def applies(self, family: str) -> bool:
        return "*" in self.families or family in self.families

    @property
    def search_keys(self) -> tuple[str, ...]:
        """R1 检索（"全文别处是否已有该信息"）用的正则集合。

        检索键的语义就是 `self.id`（如 delivery_time / payment_account 风格）；
        它们只在 anchor 命中的窗口内再找具体值，避免"全文任意数字都算已有"。
        """
        return self.coverage_keys or self.anchors


R_NUM = r"\d+(?:[.,]\d+)*"

R_DATE = r"\d{4}\s*[-/年.]\s*\d{1,2}(?:\s*[-/月.]\s*\d{1,2}\s*日?)?"

R_DUR = r"\d+\s*(?:个)?\s*(?:工作日|日历日|日|天|个月|月|年|周|小时|分钟)"

R_RELDAY = (
    r"(?:合同(?:生效|签订|签署|成立)|验收|交付|到货|结算|对账|开票|收到)[^。；，\n]{0,10}(?:后|起|之内|内)\s*"
    + R_DUR
)

R_MONEY = r"(?:人民币|¥|￥)?\s*" + R_NUM + r"\s*(?:元|万元|亿元|块)(?:整)?"

R_PCT = r"\d+(?:\.\d+)?\s*(?:%|‰|百分之[一二三四五六七八九十]+|千分之[一二三四五六七八九十]+)"

R_ADDR = r"[^，。；\n：:]{2,20}(?:省|市|区|县|镇|街道|路|街|巷|号|楼|栋|室|层|园区|大厦|广场)"

R_PHONE = (
    r"(?:0\d{2,3}[-－\s]?\d{7,8}(?:[-－]\d{1,5})?|1[3-9]\d{9}|[0-9]{3,4}[Xx*＊]{2,}[0-9]{3,4})"
)

R_STD = r"(?:GB/?T?\s*\d+(?:[.—-]\d+)?|ISO\s*\d+|JGJ\s*\d+|GB\s*\d+|Q/[\w\-]+|《[^》]{2,30}(?:标准|规范|导则|办法)》)"

R_ACCT = r"\d[\d\-\s]{7,30}"

R_ORG = r"[\u4e00-\u9fa5A-Za-z（）()·*＊Xx]{2,40}(?:公司|集团|厂|中心|事务所|医院|学校|大学|研究院|合作社|经营部|商行|工作室)"

R_ANY_VALUE = r"[^，。；\n：:]{2,40}"


def _S(**kw) -> SlotSpec:
    return SlotSpec(**kw)


SLOTS: dict[str, SlotSpec] = {
    s.id: s
    for s in (
        # ---------------- 当事人 / 签署 ----------------
        _S(
            id="party_names",
            zh="双方（或多方）当事人名称",
            clause_kinds=("party", "signature"),
            necessity="core",
            anchors=(
                "甲方",
                "乙方",
                "供方",
                "需方",
                "出租人",
                "承租人",
                "委托人",
                "受托人",
                "买方",
                "卖方",
                "用人单位",
                "劳动者",
                "丙方",
            ),
            value_patterns=(R_ORG, r"[：:]\s*[\u4e00-\u9fa5A-Za-z*＊Xx]{2,}"),
            boundary=("R5_anonymized_mask",),
            note="名称里的 XX 是脱敏（R5），同一简称在全文一致即可。",
        ),
        _S(
            id="party_address",
            zh="当事人住所/联系地址",
            clause_kinds=("party", "signature", "notice"),
            necessity="conditional",
            anchors=("地址", "住所", "住址", "注册地", "办公地", "通讯地址"),
            labels=("地址", "住所", "住址", "通讯地址", "联系地址"),
            trigger=(r"(?:地址|住所|住址|通讯地址)",),
            value_patterns=(R_ADDR, r"[Xx*＊]{2,}"),
            note="只有当信息块里已有地址标签/其他方地址时才检查；送达条款里「按合同首部地址送达」也算已给出（R1）。",
        ),
        _S(
            id="party_contact",
            zh="联系人及联系电话（含邮箱/传真）",
            clause_kinds=("party", "signature", "notice"),
            necessity="conditional",
            anchors=("联系人", "联系电话", "电话", "手机", "邮箱", "传真", "微信"),
            labels=("联系人", "联系电话", "电话", "手机", "邮箱", "传真"),
            trigger=(r"(?:联系人|联系电话|电话|手机|邮箱|传真)",),
            value_patterns=(R_PHONE, r"[\w.+-]+@[\w.-]+", r"[\u4e00-\u9fa5]{2,3}(?=\s|<|\||$)"),
            note="只写「联系人：李*」这类真正脱敏的姓氏不算缺失（R5）；标签后完全为空才算。",
        ),
        _S(
            id="sign_date",
            zh="签署日期",
            clause_kinds=("signature",),
            necessity="core",
            anchors=("日期", "签订日期", "签署日期", "订立日期"),
            labels=("日期", "签订日期", "签署日期"),
            value_patterns=(R_DATE,),
            note="XX年XX月XX日 属真空缺；标题页“日期：某年某月某日”可覆盖（R1）。",
        ),
        _S(
            id="legal_rep",
            zh="法定代表人/委托代理人",
            clause_kinds=("signature", "party"),
            necessity="optional",
            anchors=("法定代表人", "委托代理人", "授权代表"),
            labels=("法定代表人", "委托代理人", "授权代表"),
            value_patterns=(r"[\u4e00-\u9fa5]{2,4}", R_ANY_VALUE),
        ),
        _S(
            id="credit_code",
            zh="统一社会信用代码/身份证明",
            clause_kinds=("party", "signature"),
            necessity="conditional",
            anchors=("统一社会信用代码", "信用代码", "身份证号", "营业执照"),
            labels=("统一社会信用代码", "信用代码", "身份证号"),
            trigger=("统一社会信用代码", "营业执照", "身份证"),
            value_patterns=(r"[0-9A-Z]{8,}", r"[Xx*＊]{4,}"),
        ),
        # ---------------- 标的 / 数量 / 质量 ----------------
        _S(
            id="subject_name",
            zh="标的物/服务/租赁物名称",
            clause_kinds=("subject", "quantity"),
            necessity="core",
            anchors=("名称", "标的", "货物", "材料", "产品", "服务内容", "租赁物", "设备"),
            value_patterns=(r"[\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z0-9（）()·\-]{1,30}",),
            note="表格承载也算给出（R8）。",
        ),
        _S(
            id="subject_spec",
            zh="规格/型号/等级",
            clause_kinds=("subject", "quantity"),
            necessity="core",
            anchors=("规格", "型号", "牌号", "等级", "品种", "质地", "尺寸", "参数"),
            value_patterns=(
                r"[A-Za-z]*\d+[\w*×xX./\-]*",
                r"[\u4e00-\u9fa5]{1,6}(?:级|等|号)",
                R_STD,
            ),
        ),
        _S(
            id="subject_quantity",
            zh="数量及计量单位",
            clause_kinds=("subject", "quantity"),
            families=("sale",),
            necessity="core",
            anchors=("数量", "供货数量", "总量", "批次", "计量"),
            value_patterns=(
                R_NUM
                + r"\s*(?:吨|公斤|千克|kg|件|个|台|套|箱|袋|瓶|米|平方米|立方米|m³|㎡|批|页|人|份)",
                r"按(?:实际|实)?(?:验收|结算)",
                r"以[^。；，\n]{0,12}为准",
            ),
            extra_markers=(r"见(?:每批|各批)?(?:货物)?发货单",),
            soft_markers=(
                r"按(?:实际|实)(?:验收|结算|数量)",
                r"以[^。；，\n]{0,12}(?:订单|通知)为准",
            ),
            note="“”以委托人实际下达的订单为准“”属占位（可报）；但若合同明确“按实结算”且单价固定 → weak。",
        ),
        _S(
            id="subject_quality_standard",
            zh="质量标准/技术标准",
            clause_kinds=("quality",),
            necessity="core",
            anchors=("质量", "标准", "技术标准", "技术要求", "质量要求", "规格要求"),
            value_patterns=(
                R_STD,
                r"符合[^。；，\n]{0,20}(?:国家标准|行业标准|地方标准|企业标准)[^。；，\n]{0,10}?[A-Z]{2,}",
            ),
            soft_markers=(
                r"符合(?:国家|行业|地方|相应|有关)[^。；，\n]{0,8}(?:标准|规范|规定)",
                r"按(?:国家|行业|地方)[^。；，\n]{0,8}(?:规定|标准|规范)执行",
                r"国家(?:相应|有关)的?标准",
            ),
            extra_markers=(r"见附件[^。；，\n]{0,10}(?:质量|技术)(?:标准|要求)",),
            boundary=("R6_standard_reference", "R8_table_or_attachment"),
            note="引用具体标准号=present；只写“符合国家相应标准”=weak（R6），默认不报。",
        ),
        _S(
            id="price_unit",
            zh="单价/计价标准",
            clause_kinds=("price",),
            necessity="conditional",
            anchors=("单价", "计价", "价格", "标准为", "按每"),
            trigger=(r"(?:单价|计价|按每|数量|吨|件|台|平方米)",),
            value_patterns=(R_MONEY, R_PCT),
            note="统一单价覆盖全部品类的写法也算已给出（R4）；只给总价、无数量关系时不需要单价（R7）。",
        ),
        _S(
            id="price_total",
            zh="合同总价/价款金额",
            clause_kinds=("price",),
            necessity="core",
            anchors=("总价", "总额", "合同价", "合同金额", "价款", "合计", "租金为", "费用总额"),
            value_patterns=(R_MONEY, r"大写[：:][^。；，\n]{2,30}"),
            extra_markers=(r"暂定", r"以[^。；，\n]{0,12}(?:审计|结算|实际)[^。；，\n]{0,6}为准"),
            note="「暂定为」「以审计结果为准」属价款不确定 → missing_vague。",
        ),
        _S(
            id="price_tax",
            zh="含税/税率/发票类型",
            clause_kinds=("price", "payment", "tax"),
            necessity="conditional",
            anchors=("含税", "税率", "发票", "增值税", "税金"),
            trigger=("发票", "含税", "税"),
            value_patterns=(
                R_PCT + r"[^。；，\n]{0,6}(?:税率|增值税)?",
                r"(?:增值税)?(?:专用|普通)发票",
                r"发票类型[^。；，\n：:]{1,8}(?:发票|专用|普通)",
            ),
            extra_markers=(r"发票类型由双方另行约定", r"税率由双方", r"发票[^。；，\n]{0,8}另行"),
            note="已写“含13%增值税专用发票”=present；“发票类型由双方另行约定”=missing_vague。",
        ),
        _S(
            id="payment_time",
            zh="付款时间/付款条件",
            clause_kinds=("payment",),
            necessity="core",
            anchors=(
                "支付时间",
                "付款时间",
                "付款期限",
                "支付期限",
                "结算时间",
                "结算期限",
                "付款节点",
                "付款进度",
                "支付节点",
                "付清",
                "支付",
            ),
            value_patterns=(
                R_RELDAY,
                R_DATE,
                R_DUR,
                r"(?:每周|每月|每季|每季度|每年)[^。；，\n]{0,8}(?:日|前|内)",
                r"见(?:票|发票)后\s*" + R_DUR,
            ),
            extra_markers=(
                (
                    r"(?:双方|另行)?(?:约定|协商)的?(?:期限|时间|日期|金额|比例|标准)|约定期限|协商期限"
                ),
                r"支付时间由双方另行",
                r"付款时间另行",
                r"另行商定[^。；，\n]{0,6}(?:支付|付款)",
            ),
            soft_markers=(r"货到[^。；，\n]{0,6}付款", r"及时支付", r"尽快支付"),
            note="“”验收后的付款时间不能代替交付时间“——跨槽位不要顶替（R1 的反向约束）。",
        ),
        _S(
            id="payment_ratio",
            zh="付款比例/分期安排",
            clause_kinds=("payment",),
            necessity="conditional",
            anchors=("比例", "分期", "首付", "进度款", "尾款", "质保金", "%", "％"),
            trigger=(r"(?:分期|按进度|首付|预付款|尾款|质保金|比例)",),
            value_patterns=(R_PCT, r"\d+\s*成", R_MONEY),
            note="一次性付清则无需比例（R7）。",
        ),
        _S(
            id="payment_method",
            zh="支付方式（转账/电汇/承兑/现金）",
            clause_kinds=("payment",),
            necessity="core",
            anchors=("支付方式", "付款方式", "结算方式", "转账", "电汇", "承兑", "现金", "支票"),
            value_patterns=(
                r"(?:银行)?(?:转账|电汇|汇款|承兑汇票|支票|现金|微信|支付宝|对公账户)",
            ),
            extra_markers=(
                (
                    r"(?:双方|另行)?(?:约定|协商)的?(?:期限|时间|日期|金额|比例|标准)|约定期限|协商期限"
                ),
                r"支付方式由双方",
                r"方式由双方另行",
                r"以双方认可的方式",
            ),
            note="“”“货款以双方认可的方式支付”=missing_vague。",
        ),
        _S(
            id="payment_account",
            zh="收款账户（户名+开户行+账号）",
            clause_kinds=("payment", "signature", "party"),
            necessity="conditional",
            anchors=(
                "账户",
                "账号",
                "开户行",
                "户名",
                "收款",
                "汇款",
                "收款人",
                "收款信息",
                "开户信息",
                "开票信息",
                "发票信息",
                "账户信息",
                "银行账户",
                "支付账户",
            ),
            labels=(
                "户名",
                "开户行",
                "银行账号",
                "账号",
                "收款账号",
                "账户名称",
                "开户银行",
                "收款账户",
                "收款信息",
                "开户信息",
                "开票信息",
                "发票信息",
                "支付账户",
            ),
            trigger=(
                r"(?:户名|开户行|账号|收款账户|收款信息|开户信息|开票信息|支付账户|汇款账户)",
            ),
            extra_markers=(
                r"(?:收款|开户|开票|发票|银行账户|支付账户|账户)(?:信息|资料|账户)?(?:如下)?\s*[:：]\s*$",
            ),
            value_patterns=(R_ACCT, R_ORG),
            note="只有当合同出现了账户/收款信息块（或付款条款明示转账到账户）时才检查；"
            "「乙方收款信息如下：」后为空 = 信息块内部缺（最强信号之一）。",
        ),
        _S(
            id="delivery_time",
            zh="交付/交货/供货时间",
            clause_kinds=("delivery",),
            necessity="core",
            anchors=(
                "交货时间",
                "交付时间",
                "供货时间",
                "交付期限",
                "交货期",
                "供货期",
                "交货日期",
                "交付日期",
                "到货时间",
                "进场时间",
                "交付",
                "交货",
            ),
            value_patterns=(
                R_RELDAY,
                R_DATE,
                R_DUR,
                r"(?:每天|每周|每月|每批)[^。；，\n]{0,12}(?:前|内|送达)",
                r"自[^。；，\n]{2,20}至[^。；，\n]{2,20}",
                r"分批[^。；，\n]{0,12}(?:交付|交货|供货)",
            ),
            soft_markers=(
                r"以(?:需方|甲方|乙方|买方|卖方|采购方|供方)[^。；，\n]{0,6}通知为准",
                r"按(?:需方|甲方|乙方)[^。；，\n]{0,6}(?:通知|要求)供货",
            ),
            note="交付条款存在却全文没有交付时间 = 核心缺失（HANDOFF §3.1 的原始例子）。",
        ),
        _S(
            id="delivery_place",
            zh="交付/交货地点",
            clause_kinds=("delivery", "performance"),
            necessity="core",
            anchors=(
                "交货地点",
                "交付地点",
                "供货地点",
                "送货地点",
                "收货地点",
                "交付地",
                "交货地",
                "运至",
                "送达",
                "提货地",
            ),
            value_patterns=(
                R_ADDR,
                r"甲方(?:指定|所在地|仓库|厂区)",
                r"乙方(?:指定|所在地|仓库|厂区)",
                r"施工现场",
                r"项目现场",
            ),
            soft_markers=(r"(?:甲方|乙方|需方|买方)指定(?:的)?(?:地点|仓库|地址)",),
            extra_markers=(
                (
                    r"(?:双方|另行)?(?:约定|协商)的?(?:期限|时间|日期|金额|比例|标准)|约定期限|协商期限"
                ),
                r"交货地点[：:]\s*(?:$|[。；，])",
                r"交付地点[：:]\s*(?:$|[。；，])",
            ),
            note="“”“甲方指定仓库”可以表达交付地点，不因缺少门牌号认定缺失（HANDOFF 明确）→ soft。",
        ),
        _S(
            id="delivery_method",
            zh="交付方式（送货/自提/代办运输）",
            clause_kinds=("delivery",),
            necessity="conditional",
            anchors=("运输方式", "交付方式", "交货方式", "送货", "自提", "提货", "代办运输"),
            trigger=(r"(?:运输|送货|自提|提货|代办)",),
            value_patterns=(
                r"(?:供方|需方|甲方|乙方|卖方|买方)[^。；，\n]{0,8}(?:负责)?(?:运输|送货|自提|提货)",
                r"(?:公路|铁路|水路|航空|快递|物流|专线)(?:运输)?",
            ),
            extra_markers=(r"运输方式[：:]\s*(?:$|[。；，])",),
        ),
        _S(
            id="freight_bearing",
            zh="运输/装卸费用承担",
            clause_kinds=("delivery", "price"),
            necessity="conditional",
            anchors=("运费", "运输费", "装卸费", "费用承担", "费用由"),
            trigger=(r"(?:运输|运费|装卸|送货)",),
            value_patterns=(
                r"(?:运费|运输费|装卸费)[^。；，\n]{0,10}由[^。；，\n]{0,8}承担",
                r"由[^。；，\n]{0,6}承担[^。；，\n]{0,6}(?:运费|运输费|费用)",
            ),
            note="自提/买方上门提货则运费条款不适用（R7）。",
        ),
        # ---------------- 验收 ----------------
        _S(
            id="acceptance_standard",
            zh="验收标准/依据",
            clause_kinds=("acceptance",),
            necessity="core",
            anchors=("验收标准", "验收依据", "检验标准", "验收", "检验"),
            value_patterns=(
                R_STD,
                r"按[^。；，\n]{0,20}(?:合同|方案|图纸|样品|封样|清单|标准)[^。；，\n]{0,10}(?:验收|检验)",
                r"(?:数量|外观|规格|资料|性能|功能)[^。；，\n]{0,6}验收",
            ),
            soft_markers=(r"按(?:国家|行业|地方|有关)[^。；，\n]{0,8}(?:标准|规定)进行验收",),
            extra_markers=(r"验收标准[：:]\s*(?:$|[。；，])",),
        ),
        _S(
            id="acceptance_time",
            zh="验收/异议期限",
            clause_kinds=("acceptance",),
            necessity="core",
            anchors=(
                "验收期限",
                "异议期",
                "提出异议",
                "验收时间",
                "检验期限",
                "日内提出",
                "验收",
                "检验",
            ),
            value_patterns=(R_DUR, R_RELDAY, r"(?:当场|及时|立即)(?:验收|检验|提出)"),
            soft_markers=(r"及时(?:验收|检验|提出异议)", r"合理(?:的)?(?:期限|期间)"),
            extra_markers=(
                (
                    r"(?:双方|另行)?(?:约定|协商)的?(?:期限|时间|日期|金额|比例|标准)|约定期限|协商期限"
                ),
                r"验收期限[：:]\s*(?:$|[。；，])",
            ),
            note="'当场验收'算具体到可执行（present）；'及时验收'=weak。",
        ),
        _S(
            id="acceptance_person",
            zh="验收人/签字确认人",
            clause_kinds=("acceptance",),
            necessity="optional",
            anchors=("指定", "验收人", "签字确认", "指定人员"),
            value_patterns=(r"(?:指定|由)[^。；，\n]{0,6}[\u4e00-\u9fa5]{2,4}(?:负责|签字|确认)",),
        ),
        _S(
            id="warranty_period",
            zh="质保期/保修期及起算点",
            clause_kinds=("warranty", "quality"),
            necessity="conditional",
            anchors=("质保期", "保修期", "保证期", "保质期", "质保", "保修"),
            trigger=(r"(?:质保|保修|保质|保证期)",),
            value_patterns=(R_DUR, r"自[^。；，\n]{2,24}起[^。；，\n]{0,6}" + R_DUR),
            extra_markers=(r"质保期[：:]\s*(?:$|[。；，])", r"具体期限由双方"),
            note="“”“具体期限由双方在本合同中明确约定为24个月”这类虽然绕，但有值=present。",
        ),
        _S(
            id="risk_transfer",
            zh="风险转移时点",
            clause_kinds=("risk_transfer", "delivery"),
            necessity="conditional",
            anchors=("风险", "毁损", "灭失"),
            trigger=(r"(?:风险|毁损|灭失)",),
            value_patterns=(
                r"(?:验收|签收|交付|交付后|签收后|所有权)[^。；，\n]{0,12}(?:前|后|时)?[^。；，\n]{0,8}(?:由[^。；，\n]{0,6}承担|转移)",
            ),
            note="一般法律风险，不是缺失（R3）；只在已有风险条款内部表述空洞时考虑。",
        ),
        # ---------------- 违约 / 解除 ----------------
        _S(
            id="breach_penalty",
            zh="违约金计算标准（比例/日费率/定额）",
            clause_kinds=("breach",),
            necessity="core",
            anchors=("违约金", "逾期", "滞纳金", "罚款", "罚则"),
            value_patterns=(
                R_PCT,
                R_MONEY,
                r"每(?:逾期)?(?:一)?日[^。；，\n]{0,12}" + R_PCT,
                r"按[^。；，\n]{0,16}(?:万分之|千分之|百分之|‰|%)",
            ),
            extra_markers=(r"违约金(?:标准|数额|比例)?(?:另行|待|由双方)", r"应支付违约金[。；]"),
            soft_markers=(r"承担(?:相应|全部|一切)(?:的)?(?:违约)?责任",),
            note="只在“违约金”三个字出现却无任何计算方式时才算 missing；纯“承担违约责任”=weak。",
        ),
        _S(
            id="breach_cap",
            zh="赔偿责任范围/上限",
            clause_kinds=("breach",),
            necessity="optional",
            anchors=("赔偿范围", "损失", "上限", "不超过"),
            value_patterns=(
                R_MONEY,
                r"(?:直接|间接|实际|可得利益)[^。；，\n]{0,6}损失",
                r"不超过[^。；，\n]{0,12}",
            ),
            note="缺责任上限是一般法律风险（R3），不作为缺失。",
        ),
        _S(
            id="termination_condition",
            zh="解除/终止条件与程序",
            clause_kinds=("termination",),
            necessity="conditional",
            anchors=("解除", "终止", "解除条件", "有权解除"),
            trigger=(r"(?:解除|终止)",),
            value_patterns=(
                r"(?:逾期|未按|违反|不能履行|不可抗力|协商一致)[^。；，\n]{0,24}(?:解除|终止)",
                r"(?:书面)?通知[^。；，\n]{0,8}(?:解除|终止)",
            ),
            soft_markers=(r"重大违约", r"严重违约", r"其他[^。；，\n]{0,8}情形"),
            note="“”“重大违约”这类概括表述属 weak；具体列举=present。缺解除权=一般法律风险（R3）。",
        ),
        _S(
            id="force_majeure_scope",
            zh="不可抗力范围与处理",
            clause_kinds=("force_majeure",),
            necessity="optional",
            anchors=("不可抗力",),
            value_patterns=(
                r"(?:战争|动乱|地震|洪水|台风|疫情|政府行为|自然灾害)",
                r"通知[^。；，\n]{0,10}(?:对方|相对方)",
            ),
            note="缺不可抗力条款是一般法律风险（R3），不报。",
        ),
        _S(
            id="dispute_institution",
            zh="争议解决机构（法院/仲裁委）",
            clause_kinds=("dispute",),
            necessity="core",
            anchors=("仲裁委员会", "仲裁委", "人民法院", "法院", "管辖", "提交", "仲裁", "诉讼"),
            value_patterns=(
                r"[\u4e00-\u9fa5]{2,20}(?:仲裁委员会|仲裁院)",
                r"[\u4e00-\u9fa5]{2,20}(?:人民法院|法院)",
                r"(?:合同)?(?:履行地|签订地|被告住所地|原告住所地)[^。；，\n]{0,10}(?:法院|人民法院)",
            ),
            extra_markers=(
                r"提交\s*[/／]\s*仲裁委员会",
                r"提交\s*[_＿]{2,}",
                r"仲裁委员(?:会)?[：:]\s*(?:$|[。；，])",
            ),
            soft_markers=(r"依法向[^。；，\n]{0,10}(?:人民法院|法院)起诉",),
            note="“”提交 / 仲裁委员会仲裁“这类空白 = 强缺失；”或裁或审“是无效风险但机构仍明确 → 不算缺失（R3/R4）。",
        ),
        _S(
            id="applicable_law",
            zh="适用法律",
            clause_kinds=("dispute",),
            necessity="conditional",
            anchors=("适用法律", "法律适用", "准据法", "适用中华人民共和国"),
            trigger=(r"适用法律|法律适用|准据法|涉外|境外",),
            value_patterns=(r"适用(?:中华人民共和国|中国|[^。；，\n]{2,12})法律",),
            extra_markers=(
                r"均适用法律",
                r"适用\s*法律",
            ),
            note="无涉外因素时属一般法律风险（R7），不报。",
        ),
        # ---------------- 保密 / 知产 ----------------
        _S(
            id="confidentiality_scope",
            zh="保密信息范围与义务",
            clause_kinds=("confidentiality",),
            necessity="conditional",
            anchors=("保密信息", "商业秘密", "保密义务", "不得披露", "保密范围"),
            trigger=(r"(?:保密|商业秘密)",),
            value_patterns=(
                r"(?:技术|经营|财务|客户|图纸|数据|方案|资料)[^。；，\n]{0,10}(?:信息|秘密|资料)",
                r"不得(?:向[^。；，\n]{0,8})?(?:披露|泄露|公开)",
            ),
            note="缺保密违约金是一般风险（R3）；但保密条款内“违约金”出现却无标准 → breach_penalty 跨条款检查。",
        ),
        _S(
            id="confidentiality_period",
            zh="保密期限",
            clause_kinds=("confidentiality",),
            necessity="optional",
            anchors=("保密期限", "保密期", "年"),
            value_patterns=(R_DUR, r"长期", r"永久", r"合同终止后\s*" + R_DUR),
            note="保密期限缺失通常是一般法律风险（R3）。",
        ),
        _S(
            id="ip_ownership",
            zh="成果/知识产权归属",
            clause_kinds=("ip",),
            necessity="conditional",
            anchors=("归属", "所有权", "知识产权", "著作权", "专利申请权"),
            trigger=(r"(?:知识产权|成果|著作权|专利)",),
            value_patterns=(
                r"(?:归|属于)[^。；，\n]{0,10}(?:甲方|乙方|双方|委托方|受托方)[^。；，\n]{0,6}(?:所有|享有)?",
                r"(?:甲方|乙方|双方)[^。；，\n]{0,8}(?:享有|拥有)[^。；，\n]{0,8}",
            ),
            note="成果归属缺失在服务/技术合同里常被 gold 标；买卖合同不适用（R7）。",
        ),
        # ---------------- 通知 / 期限 / 附件 ----------------
        _S(
            id="notice_way",
            zh="通知方式与送达规则",
            clause_kinds=("notice",),
            necessity="core",
            anchors=("通知方式", "送达方式", "书面形式", "视为送达", "送达"),
            value_patterns=(
                r"(?:书面|专人|快递|特快专递|传真|电子邮件|邮件|挂号信|公告)",
                r"(?:签收|寄出|发出)[^。；，\n]{0,10}(?:视为送达|之日)",
            ),
            extra_markers=(r"通知方式[：:]\s*(?:$|[。；，])",),
        ),
        _S(
            id="notice_address",
            zh="送达地址/联系人信息",
            clause_kinds=("notice",),
            necessity="core",
            anchors=("送达地址", "地址", "联系人", "联系方式", "联系地址", "送达信息"),
            labels=("送达地址", "地址", "联系人", "联系电话", "联系方式"),
            value_patterns=(R_ADDR, R_PHONE, R_ORG),
            note="“”送达信息：本合同尾部载明…“=present（R1，尾部已有）。",
        ),
        _S(
            id="term_period",
            zh="合同期限/有效期起止",
            clause_kinds=("term",),
            necessity="core",
            anchors=("期限", "有效期", "合同期", "服务期", "租赁期", "工期", "自", "起至"),
            value_patterns=(
                r"自\s*" + R_DATE + r"\s*(?:起)?至\s*" + R_DATE,
                R_DUR,
                r"\d+\s*年",
                r"(?:长期|无固定期限)",
            ),
            extra_markers=(
                (
                    r"(?:双方|另行)?(?:约定|协商)的?(?:期限|时间|日期|金额|比例|标准)|约定期限|协商期限"
                ),
                r"自XX年",
                r"XX年XX月",
                r"期限[：:]\s*(?:$|[。；，])",
            ),
            note="期限条款存在但起止写 XX 年 XX 月 = 强缺失。",
        ),
        _S(
            id="effective_condition",
            zh="生效条件",
            clause_kinds=("term", "signature"),
            necessity="conditional",
            anchors=("生效", "签字盖章", "成立"),
            trigger=(r"生效",),
            value_patterns=(
                r"自[^。；，\n]{0,12}(?:签字|盖章|签署)[^。；，\n]{0,6}(?:之日)?(?:起)?生效",
                r"(?:双方)?(?:签字|盖章)[^。；，\n]{0,6}生效",
            ),
            note="这是形式条款，缺失一般不是 gold；仅在已有生效句内部空泛时考虑。",
        ),
        _S(
            id="attachments_list",
            zh="附件清单及效力",
            clause_kinds=("attachments",),
            necessity="conditional",
            anchors=("附件", "附录", "补充协议", "组成"),
            trigger=(r"附件|附录",),
            value_patterns=(
                r"《[^》]{2,30}》",
                r"附件[一二三四五六七八九十\d]?[：:][^。；，\n]{2,}",
            ),
            note="“”“本合同附件包括但不限于《…》”“=present；只说”附件另附“无清单 → weak。",
        ),
        # ---------------- 租赁族专属 ----------------
        _S(
            id="lease_object",
            zh="租赁物名称/坐落/面积/现状",
            clause_kinds=("subject", "performance"),
            families=("lease",),
            necessity="core",
            anchors=(
                "租赁物",
                "房屋",
                "设备",
                "场地",
                "坐落",
                "面积",
                "楼层",
                "房号",
                "数量",
                "型号",
            ),
            value_patterns=(
                R_ADDR,
                R_NUM + r"\s*(?:平方米|㎡|平米|m2|台|套|间|层)",
                r"[\u4e00-\u9fa5]{2,20}(?:房屋|大厦|写字楼|商铺|厂房|库房|设备)",
            ),
            note="租赁标的必须可识别；只写“甲方房屋”=weak。",
        ),
        _S(
            id="lease_use",
            zh="租赁用途",
            clause_kinds=("subject", "rights_obligations"),
            families=("lease",),
            necessity="conditional",
            anchors=("用途", "作为", "用于", "经营"),
            trigger=(r"用途|作为|用于",),
            value_patterns=(
                r"(?:用于|作为)[^。；，\n]{2,20}(?:经营|办公|仓储|居住|生产|存放|使用)",
                r"用途[：:][^。；，\n]{2,}",
            ),
            note="只在已有用途句内部空泛时考虑。",
        ),
        _S(
            id="lease_term",
            zh="租赁期限",
            clause_kinds=("term",),
            families=("lease",),
            necessity="core",
            anchors=("租赁期", "租期", "租赁期限", "期限"),
            value_patterns=(r"自\s*" + R_DATE + r"\s*(?:起)?至\s*" + R_DATE, R_DUR, r"\d+\s*年"),
            extra_markers=(
                (
                    r"(?:双方|另行)?(?:约定|协商)的?(?:期限|时间|日期|金额|比例|标准)|约定期限|协商期限"
                ),
                r"自XX年",
                r"XX年XX月",
            ),
        ),
        _S(
            id="rent_amount",
            zh="租金标准/总额",
            clause_kinds=("price",),
            families=("lease",),
            necessity="core",
            anchors=("租金", "月租", "年租", "租金标准", "租金共计", "租金为"),
            value_patterns=(R_MONEY, R_MONEY + r"\s*/?\s*(?:月|年|季|平方米|㎡)"),
        ),
        _S(
            id="rent_payment",
            zh="租金支付周期与方式",
            clause_kinds=("payment",),
            families=("lease",),
            necessity="core",
            anchors=("支付", "付款", "缴纳", "预付", "押一付", "每"),
            value_patterns=(
                r"(?:每|按)(?:月|季|季度|半年|年)[^。；，\n]{0,8}(?:支付|缴纳|预付)",
                r"押[一二三四五六七八九十\d]付[一二三四五六七八九十\d]",
                R_RELDAY,
                R_DUR,
            ),
        ),
        _S(
            id="deposit",
            zh="押金/保证金金额与退还",
            clause_kinds=("price", "payment"),
            families=("lease", "service"),
            necessity="conditional",
            anchors=("押金", "保证金", "定金"),
            trigger=(r"(?:押金|保证金|定金)",),
            value_patterns=(R_MONEY, r"押[一二三四五六七八九十\d]付[一二三四五六七八九十\d]"),
            extra_markers=(
                (
                    r"(?:双方|另行)?(?:约定|协商)的?(?:期限|时间|日期|金额|比例|标准)|约定期限|协商期限"
                ),
                r"押金[：:]\s*(?:$|[。；，])",
            ),
        ),
        _S(
            id="other_fees",
            zh="水电/物业/税费等其他费用承担",
            clause_kinds=("payment", "price", "tax"),
            families=("lease",),
            necessity="conditional",
            anchors=("水费", "电费", "物业费", "取暖费", "税费", "其他费用", "费用承担"),
            trigger=(r"(?:水费|电费|物业|取暖|税费|其他费用)",),
            value_patterns=(
                r"(?:水费|电费|物业费|取暖费|税费)[^。；，\n]{0,12}由[^。；，\n]{0,4}(?:甲方|乙方|承租|出租)",
                r"按(?:实际|表)[^。；，\n]{0,8}(?:计量|收取)",
            ),
        ),
        _S(
            id="repair_duty",
            zh="维修/修缮责任",
            clause_kinds=("rights_obligations", "warranty"),
            families=("lease",),
            necessity="conditional",
            anchors=("维修", "修缮", "养护", "负责修理"),
            trigger=(r"(?:维修|修缮|养护)",),
            value_patterns=(
                r"(?:甲方|乙方|出租人|承租人)[^。；，\n]{0,10}(?:负责|承担)[^。；，\n]{0,10}(?:维修|修缮|费用)",
            ),
        ),
        # ---------------- 服务族专属 ----------------
        _S(
            id="service_scope",
            zh="服务内容/范围",
            clause_kinds=("subject",),
            families=("service",),
            necessity="core",
            anchors=("服务内容", "服务范围", "工作内容", "委托", "项目", "事项"),
            value_patterns=(r"\d+[、.．]", r"(?:包括|包含|如下)[：:]"),
            extra_markers=(
                r"服务内容[：:]\s*(?:$|[。；，])",
                r"具体(?:服务)?内容[^。；，\n]{0,10}(?:另行|待)",
            ),
            note="服务范围只写“具体内容另行协商”=强缺失。",
        ),
        _S(
            id="service_standard",
            zh="服务标准/考核指标",
            clause_kinds=("quality",),
            families=("service",),
            necessity="conditional",
            anchors=("服务标准", "质量标准", "考核", "要求", "指标"),
            trigger=(r"(?:服务标准|考核|质量要求|指标|服务要求)",),
            value_patterns=(R_STD, R_PCT, R_NUM + r"\s*(?:页|份|次|人|天|小时)", r"不低于"),
            soft_markers=(
                r"符合(?:国家|行业)[^。；，\n]{0,8}(?:标准|规范)",
                r"满足[^。；，\n]{0,10}要求",
            ),
            note="服务类缺失高频项：有考核条款但没指标 → missing_absent。",
        ),
        _S(
            id="service_place",
            zh="服务履行地点",
            clause_kinds=("performance", "subject"),
            families=("service",),
            necessity="core",
            anchors=("服务地点", "履行地点", "服务地", "实施地", "现场", "所在地"),
            value_patterns=(
                R_ADDR,
                r"(?:甲方|乙方)[^。；，\n]{0,6}(?:所在地|指定地点|办公场所|现场)",
            ),
            note="服务类核心缺失之一（manual 参考里也出现过）。",
        ),
        _S(
            id="service_term",
            zh="服务期限",
            clause_kinds=("term",),
            families=("service",),
            necessity="core",
            anchors=("服务期限", "服务期", "期限", "有效期"),
            value_patterns=(r"自\s*" + R_DATE + r"\s*(?:起)?至\s*" + R_DATE, R_DUR, r"\d+\s*个?月"),
            extra_markers=(
                (
                    r"(?:双方|另行)?(?:约定|协商)的?(?:期限|时间|日期|金额|比例|标准)|约定期限|协商期限"
                ),
                r"自XX年",
            ),
        ),
        _S(
            id="service_fee",
            zh="服务费总额与计价方式",
            clause_kinds=("price",),
            families=("service",),
            necessity="core",
            anchors=("服务费", "费用", "酬金", "价款", "总额", "计费"),
            value_patterns=(R_MONEY, r"按[^。；，\n]{0,10}(?:费率|标准|人天|人月)"),
        ),
        _S(
            id="deliverable",
            zh="交付成果形式/份数",
            clause_kinds=("subject", "delivery", "acceptance"),
            families=("service", "sale"),
            necessity="conditional",
            anchors=("成果", "报告", "方案", "交付物", "份数", "文档", "资料"),
            trigger=(r"(?:成果|报告|方案|交付物|份数)",),
            value_patterns=(
                r"《[^》]{2,30}》",
                r"\d+\s*(?:份|套|册|页)",
                r"(?:纸质|电子)(?:版|文档)",
            ),
        ),
        # ---------------- 劳动族（复赛可能扩展） ----------------
        _S(
            id="labor_position",
            zh="工作岗位",
            clause_kinds=("subject",),
            families=("service",),
            necessity="optional",
            anchors=("岗位", "职位", "职务", "工作内容"),
            value_patterns=(r"[\u4e00-\u9fa5]{2,12}(?:岗|职位|岗位)",),
        ),
        _S(
            id="wage_amount",
            zh="工资/报酬数额",
            clause_kinds=("price",),
            families=("service",),
            necessity="optional",
            anchors=("工资", "月薪", "报酬", "薪酬"),
            value_patterns=(R_MONEY,),
            soft_markers=(r"按[^。；，\n]{0,10}(?:制度|规定)执行",),
            note="“”“按甲方薪酬管理制度执行”属工资数额不定 → 参考里被算作支付风险。",
        ),
        _S(
            id="social_insurance",
            zh="社会保险",
            clause_kinds=("rights_obligations", "other"),
            families=("service",),
            necessity="optional",
            anchors=("社会保险", "社保", "五险"),
            value_patterns=(r"(?:依法)?(?:参加|缴纳)[^。；，\n]{0,10}(?:社会保险|社保)",),
        ),
    )
}

STRONG_VAGUE_MARKERS: tuple[str, ...] = (
    r"另行(?:协商|商定|约定|签订|确定|通知|明确)",
    r"待(?:定|商定|确定|补充|确认|明确|通知)",
    r"(?:以|按)实际[^。；，\n]{0,10}(?:为准|结算|计算|数量|金额|发生)",
    r"据实(?:结算|计算)",
    r"由(?:双方|甲乙双方|各方)(?:协商|另行|共同)(?:确定|约定|商定|补充)",
    r"(?:_|＿){2,}",
    r"【\s*】|\[\s*\]|（\s*）|\(\s*\)",
    r"\.{4,}|…{2,}",
)

_STRONG_RX = tuple(re.compile(p) for p in STRONG_VAGUE_MARKERS)

INFO_BLOCK_HDR_RX = re.compile(
    r"(?:收款|开户|开票|发票|账户|账号|户名|银行|送达|联系|通信|联络|地址|押金|保证金|附件|清单)"
)

_BLOCK_SLOT_RULES: tuple[tuple[str, str], ...] = (
    (r"收款|开户|开票|发票|账户|账号|户名|银行", "payment_account"),
    (r"送达|联络|通信|收件", "notice_address"),
    (r"地址", "party_address"),
    (r"电话|手机|传真|邮箱|联系人", "party_contact"),
    (r"签署日期|签订日期|日期", "sign_date"),
    (r"法定代表人|委托代理人|授权代表|签字|盖章", "legal_rep"),
    (r"押金|保证金", "deposit"),
    (r"附件|清单", "attachments_list"),
)


def slot_for_info_block(label: str) -> str:
    """把信息块标题/标签映射到最可能的槽位（默认 payment_account）。"""
    for pat, sid in _BLOCK_SLOT_RULES:
        if re.search(pat, label):
            return sid
    return "payment_account"


def all_labels() -> tuple[str, ...]:
    """所有槽位 labels 的并集（信息块空白判定用），长标签优先。"""
    seen: dict[str, None] = {}
    for spec in SLOTS.values():
        for lab in spec.labels:
            seen.setdefault(lab, None)
    return tuple(sorted(seen, key=len, reverse=True))


_CLAUSE_HEADING_RX = re.compile(
    r"^\s*(?:第[一二三四五六七八九十百零〇\d]+[条款节部分]"
    r"|[一二三四五六七八九十]+[、.．]"
    r"|（[一二三四五六七八九十]+）"
    r"|\([一二三四五六七八九十]+\))"
)


def _is_heading(text: str) -> bool:
    """是否是"条款级"编号标题。

    只认 `第X条/第X节/第X部分`、`一、`、`（一）`；**不认**裸阿拉伯数字 `1.`，
    因为后者绝大多数是条款内部的列举项，认它会把一个条款切碎成十几个"条款"，
    导致同一条款被重复判定（覆盖统计与召回都会失真）。
    """
    return bool(_CLAUSE_HEADING_RX.match(text.strip()))


_CN_DIGITS = {
    "零": 0,
    "〇": 0,
    "壹": 1,
    "贰": 2,
    "叁": 3,
    "肆": 4,
    "伍": 5,
    "陆": 6,
    "柒": 7,
    "捌": 8,
    "玖": 9,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

_CN_UNITS = {"拾": 10, "佰": 100, "仟": 1000, "十": 10, "百": 100, "千": 1000}


def cn_number(token: str) -> int | None:
    """中文数字 → int（支持 十一/二十三/一百零五/壹拾贰/叁万 等；仅整数部分）。"""
    t = (token or "").strip()
    if not t:
        return None
    if t.isdigit():
        return int(t)
    total = 0
    section = 0
    number = 0
    for ch in t:
        if ch in _CN_DIGITS:
            number = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            if number == 0 and unit == 10:
                number = 1
            section += number * unit
            number = 0
        elif ch in ("万", "亿"):
            section += number
            total += section * (10000 if ch == "万" else 100000000)
            section = 0
            number = 0
        else:
            return None
    return total + section + number


INFO_BLOCK_EXTRA_LABELS: tuple[str, ...] = (
    "发票抬头",
    "抬头",
    "税号",
    "纳税人识别号",
    "识别号",
    "发票类型",
    "收件人",
    "收件单位",
    "电子邮箱",
    "邮箱",
    "传真",
    "开户名称",
    "帐号",
    "开户银行",
    "开户行",
)

INFO_BLOCK_PLACEHOLDERS: tuple[str, ...] = (
    "-",
    "—",
    "/",
    "／",
    "无",
    "□",
    "待填",
    "待定",
    "暂定",
    "略",
    "：",
    ":",
)

INFO_BLOCK_FIELD_GROUPS: dict[str, dict[str, tuple[str, ...]]] = {
    "payment_account": {
        "户名": ("户名", "账户名称", "开户名称", "收款账户"),
        "账号": ("账号", "帐号", "银行账号", "收款账号", "支付账户"),
        "开户行": ("开户行", "开户银行"),
    },
    "notice_address": {
        "地址": ("地址", "送达地址", "通讯地址", "联系地址", "住所", "住址"),
        "联系人": ("联系人",),
        "电话": ("联系电话", "电话", "手机", "传真"),
        "邮箱": ("邮箱", "电子邮箱"),
    },
    "party_contact": {
        "联系人": ("联系人",),
        "电话": ("联系电话", "电话", "手机", "传真"),
        "邮箱": ("邮箱", "电子邮箱"),
        "地址": ("地址", "通讯地址", "联系地址", "住所", "住址"),
    },
    "party_address": {
        "地址": ("地址", "通讯地址", "联系地址", "住所", "住址"),
    },
    "sign_date": {
        "日期": ("日期", "签订日期", "签署日期"),
    },
    "attachments_list": {
        "附件/清单": ("附件", "清单", "附件清单", "采购清单"),
    },
    "price_tax": {
        "发票类型": ("发票类型",),
        "税号": ("税号", "纳税人识别号", "识别号"),
        "税率": ("税率",),
        # 发票块里"户名/购买方名称"可代抬头
        "抬头": ("发票抬头", "抬头", "户名", "购买方名称"),
    },
}

INFO_BLOCK_REQUIRED: dict[str, tuple[str, ...]] = {
    "payment_account": ("户名", "账号", "开户行"),
    "notice_address": ("地址", "联系人", "电话"),
    "party_contact": ("联系人", "电话"),
    "party_address": ("地址",),
    "sign_date": ("日期",),
    "attachments_list": ("附件/清单",),
    "price_tax": ("抬头", "税号"),
}


def info_block_units(paras: Mapping[int, str], max_block: int = 12) -> list[dict]:
    """把合同切成"信息块单元"（标题 + 块内子字段），供 block 级完整性判定/评测复用。

    定义（与 `scan_info_block_gaps` 的标题口径同源，块模型与 loc 侧 v4 对齐）：
    * 标题段：去空白后 ≤30 字、以冒号结尾、含 `INFO_BLOCK_HDR_RX` 关键词；
    * 块范围：标题段内换行后的行 + 后续连续非空段落，直到下一个"标题式"段落
      （条款编号 `_is_heading` / 标题关键词段 / 阿拉伯编号小节 / 签字段；**不含块内子字段行**，如「开户行：」）
      或缺失 pid，最多 ``max_block`` 段；同段 `标题：\n子字段：值` 的子字段计入本块。
    * 子字段：``label[:：]value``，label ∈ 槽位 labels ∪ INFO_BLOCK_EXTRA_LABELS，按
      `INFO_BLOCK_FIELD_GROUPS[slot]` 归并为 canonical 字段。

    返回每条：
        {header_pid, header_text, slot, pids, fields:[{pid,label,canonical,value,blank,masked,vague}],
         present:[canonical], missing:[canonical], blank_fields:[pid], masked_fields:[pid]}
    ``present`` = 有具体值的 canonical；``missing`` = 该槽位字段组中"未出现或为空"的 canonical 字段。
    """
    labels = tuple(all_labels()) + INFO_BLOCK_EXTRA_LABELS
    norm_label = {re.sub(r"\s+", "", x): x for x in labels}
    alt = (
        "(?:"
        + "|".join(
            r"\s*".join(re.escape(c) for c in x) for x in sorted(norm_label, key=len, reverse=True)
        )
        + ")"
    )
    field_rx = re.compile(r"(?:^|[\n；;（(])\s*(" + alt + r")\s*[:：]\s*([^\n；;。]{0,40})")
    groups = INFO_BLOCK_FIELD_GROUPS

    def _canon(slot: str, label: str) -> str:
        n = re.sub(r"\s+", "", label)
        for canon, aliases in (groups.get(slot) or {}).items():
            if any(re.sub(r"\s+", "", a) == n for a in aliases):
                return canon
        return label

    def _block_slot_for(header: str) -> str:
        # 发票/开票块（无银行/收款词）→ price_tax；否则沿用 _BLOCK_SLOT_RULES
        if re.search(r"票|开票|发票", header) and not re.search(
            r"账户|账号|户名|收款|银行", header
        ):
            return "price_tax"
        return slot_for_info_block(header)

    def _is_section_heading(t: str) -> bool:
        """阿拉伯编号新小节（"13.4 地址变更"、"3.以上通知及送达的认定"）→ 块外。"""
        return bool(re.match(r"^\d+(?:\.\d+)*\s*[、.．]\s*\S", t)) and len(t) <= 24

    def _is_signature(t: str) -> bool:
        """签字/盖章/签署页段 → 块外。"""
        return bool(re.search(r"签字|盖章|签章", t)) and bool(re.search(r"（|\(", t))

    def _is_block_heading(t: str) -> bool:
        t = (t or "").strip()
        if not t or len(t) > 30 or not re.search(r"[:：]\s*$", t):
            return False
        if not INFO_BLOCK_HDR_RX.search(t):
            return False
        # 以已知子字段标签开头（"联系电话：…"、"单位地址："）→ 是字段行，不是块标题
        if re.match(r"^" + alt + r"\s*[:：]", t):
            return False
        n = re.sub(r"[\s：:]", "", t)
        # 块内子字段行（"开户行："）或重复标签行（"联系电话： 联系电话："）不是新标题
        if n in {re.sub(r"[\s：:]", "", x) for x in norm_label}:
            return False
        if re.fullmatch(r"(.{2,12})\1", n):
            return False
        return True

    units: list[dict] = []
    pids = sorted(paras)
    groups = INFO_BLOCK_FIELD_GROUPS  # noqa: F841  (保持兼容；局部引用)

    def _parse_fields(text: str):
        """解析一段文本中的 ``label:value`` 子字段；返回原始字段列表（未归并 canonical）。"""
        found = []
        for line in (text or "").splitlines():
            if not line.strip():
                continue
            for m in field_rx.finditer(line):
                lab = norm_label.get(re.sub(r"\s+", "", m.group(1)), m.group(1))
                value = m.group(2).strip()
                norm_value = re.sub(r"[\s：:]", "", value)
                blank = (
                    (not value)
                    or norm_value == re.sub(r"[\s：:]", "", lab)
                    or norm_value in {re.sub(r"[\s：:]", "", x) for x in norm_label}
                    or value in INFO_BLOCK_PLACEHOLDERS
                )
                masked = bool(re.search(r"XX|xx|ＸＸ|××", value)) and not re.search(
                    r"[年月日]$", value
                )
                vague = any(rx.search(value) for rx in _STRONG_RX) if value else False
                found.append(
                    {"label": lab, "value": value, "blank": blank, "masked": masked, "vague": vague}
                )
        return found

    for idx, pid in enumerate(pids):
        raw_lines = [ln.strip() for ln in (paras.get(pid) or "").splitlines() if ln.strip()]
        if not raw_lines or not _is_block_heading(raw_lines[0]):
            continue
        header = raw_lines[0]
        slot = _block_slot_for(header)
        canon_of = lambda lab: _canon(slot, lab)  # noqa: E731
        entries: list[dict] = []  # 每个 {pid, label, canonical, value, blank, masked, vague}
        block_pids = [pid]

        # header 同段换行后的行：只算该 pid 的子字段（同段）
        for f in _parse_fields("\n".join(raw_lines[1:])):
            entries.append({"pid": pid, **f, "canonical": canon_of(f["label"])})

        # 后续段落：只收"含至少一个 label:value"的段落；遇到非空非子字段段落即停；空段跳过
        for q in pids[idx + 1 :]:
            if q > pid + max_block:
                break
            t = (paras.get(q) or "").strip()
            if not t:
                continue
            if _is_heading(t) or _is_block_heading(t) or _is_section_heading(t) or _is_signature(t):
                break
            parsed = _parse_fields(t)
            if not parsed:
                break  # 最后子字段之后的正文 → 块结束
            block_pids.append(q)
            for f in parsed:
                entries.append({"pid": q, **f, "canonical": canon_of(f["label"])})

        subfield_pids = sorted({e["pid"] for e in entries})
        if not subfield_pids:
            continue
        last_subfield_pid = max(subfield_pids)
        # 出口自检：splice 段必须含 ≥1 个 label:value（子字段段集合已保证；防御性校验）
        last_text = paras.get(last_subfield_pid) or ""
        if not _parse_fields(last_text):
            continue

        present: set[str] = set()
        for e in entries:
            if e["value"] and not e["blank"] and not e["vague"]:
                present.add(e["canonical"])  # 脱敏值算已填写（R5）
        required = (
            INFO_BLOCK_REQUIRED.get(slot)
            or tuple((groups.get(slot) or {}).keys())
            or tuple(SLOTS[slot].labels)
            or tuple(INFO_BLOCK_EXTRA_LABELS)
        )
        masked_canon = {e["canonical"] for e in entries if e["masked"]}
        missing = [c for c in required if c not in present and c not in masked_canon]
        units.append(
            {
                "header_pid": pid,
                "header_text": header[:70],
                "slot": slot,
                "pids": block_pids,
                "block_pids": block_pids,
                "subfield_pids": subfield_pids,
                "last_subfield_pid": last_subfield_pid,
                "splice_pid": last_subfield_pid,
                "fields": entries,
                "present": sorted(present),
                "missing": sorted(missing),
                "blank_fields": sorted({e["pid"] for e in entries if e["blank"]}),
                "masked_fields": sorted({e["pid"] for e in entries if e["masked"]}),
                "valid": True,
                "warnings": [],
                "inline": False,
            }
        )

    # ---- inline 账户块（同一行 `收款账户：户名X；开户行Y；账号Z。`，可嵌在长段中）----
    covered = {p for u in units for p in u["block_pids"]}
    inline_header_rx = re.compile(
        r"(?P<header>(?:收款|付款|银行|开户)账[户护]|收款账户信息|付款账户信息|账户信息|开户信息|"
        r"收款账户|付款账户|银行账户)\s*[:：]\s*(?P<content>[^。\n]{1,120})"
    )
    subfield_alts = r"(?:户\s*名|开户名称|账\s*号|帐\s*号|开户银行|开户行|收款账户|账户名称)"
    subfield_rx = re.compile(subfield_alts + r"\s*[:：]?\s*")

    def _inline_fields(content: str) -> list[dict]:
        matches = list(subfield_rx.finditer(content))
        found = []
        for i, m in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(content)
            value = content[m.end() : end].strip().strip("；;，,。 ")
            lab = re.sub(r"\s+", "", m.group(0)).rstrip("：:")
            found.append({"label": lab, "value": value})
        return found

    for pid in pids:
        if pid in covered:
            continue
        m = inline_header_rx.search(paras.get(pid) or "")
        if not m:
            continue
        header = m.group("header").strip()
        slot = _block_slot_for(header)
        if slot != "payment_account":
            continue  # 本版只做账户族 inline（发票 inline 留给裁决/后续）
        entries = []
        for f in _inline_fields(m.group("content")):
            lab = f["label"] if f["label"] in norm_label else f["label"]
            entries.append(
                {
                    "pid": pid,
                    "label": lab,
                    "canonical": _canon(slot, lab),
                    "value": f["value"],
                    "blank": not f["value"],
                    "masked": bool(re.search(r"XX|xx|ＸＸ|××", f["value"])),
                    "vague": any(rx.search(f["value"]) for rx in _STRONG_RX),
                }
            )
        present = {
            e["canonical"] for e in entries if e["value"] and not e["blank"] and not e["vague"]
        }
        masked_canon = {e["canonical"] for e in entries if e["masked"]}
        required = INFO_BLOCK_REQUIRED.get(slot) or tuple((groups.get(slot) or {}).keys())
        missing = [c for c in required if c not in present and c not in masked_canon]
        if not present or not missing:
            continue
        units.append(
            {
                "header_pid": pid,
                "header_text": (header + "：" + m.group("content"))[:70],
                "slot": slot,
                "pids": [pid],
                "block_pids": [pid],
                "subfield_pids": [pid],
                "last_subfield_pid": pid,
                "splice_pid": pid,
                "fields": entries,
                "present": sorted(present),
                "missing": sorted(missing),
                "blank_fields": [pid] if any(x["blank"] for x in entries) else [],
                "masked_fields": [pid] if masked_canon else [],
                "valid": True,
                "warnings": [],
                "inline": True,
            }
        )

    return units
