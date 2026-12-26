# 第三方资源

[`cail_review/checks/readings.json`](../cail_review/checks/readings.json) 的字音数据来自 [MuCGEC](https://github.com/HillZhang1999/MuCGEC) 项目中 ChERRANT 的 `scorers/ChERRANT/data/char_meta.txt`，用于校对候选字符的读音。

本项目只保留单字与读音的对应关系，去掉声调标记、保留 u 和 ü 的区别，并将去重排序后的读音转换成 JSON。原项目的 Apache License 2.0 许可文本见 [MuCGEC-LICENSE.txt](MuCGEC-LICENSE.txt)。
