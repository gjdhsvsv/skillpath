# SkillPath V1.0 新增学习资料复核清单

**本机演示复核已完成。** 2026 年 12 月 28 日，[新增包 python-v1-1](https://github.com/gjdhsvsv/skillpath/tree/main/data/seed/python-v1)的 5 份资料、27 条章节记录已获本机演示推荐许可，与[原月报包](https://github.com/gjdhsvsv/skillpath/tree/main/data/seed/python)合计 9 份资料、37 章，覆盖 8 个预设。许可限本次演示批次。其他环境导入新增资料后仍为预览，须单独核准。原网页上的新增练习也须重新复核。

先看目标成果，再打开章节链接，检查讲解是否够用、练习能否独立完成、估时是否合适。核过一项勾一项，有疑问请记下编号、卡住的步骤和实际用时。勾选只记录复核进度。

2026 年 12 月 28 日核对了全部 22 个独立页面，均返回 HTTP 200。带页内定位的条目都能找到对应标识。链接可达性、人工复核和学习者试用分别记录。

## 七个新目标

按[预设阶段](https://github.com/gjdhsvsv/skillpath/blob/main/data/seed/python-v1/goals.json)逐项加总新旧知识点的估时，包含前置，未扣除已掌握的部分。各目标有共用内容，用时不相加。章节跟练和目标验收可使用不同样例。

| 预设目标 | 分钟 | 独立完成后看什么 |
| --- | ---: | --- |
| □ 从零开始，写出第一个 Python 小程序 | 67 | 输入 `12, -3, 0, 8`，只计非负金额，得 3 笔、20 元。换成全负数得 0 笔、0 元。 |
| □ 已有编程基础，快速上手 Python | 107 | 把 12、空串、待核、0 交给同一函数。有效 2 笔、合计 12，分别报出 2 号空值和 3 号格式错误。再传空列表，结果归零。 |
| □ 在练习副本中批量整理和重命名文件 | 141 | 五份副本去掉两位数字及下划线，跳过重名和已有目标。仅 `04_丙.xlsx` 改为 `丙.xlsx`，仍有五份，复跑不再改名。 |
| □ 用 pandas 分析门店销售数据 | 91 | 8 行中排除空值、错值各 1 行，保留零。筛选乙店至少 40 元的记录，得到 2 笔。按全部 6 行汇总，甲、乙、丙各 2 笔，合计 235 元。 |
| □ 用柱状图展示门店销售额 | 50 | 从汇总表画出甲、乙、丙三店的 100、100、35 元。重开 PNG 检查单位，调换表格行序后重画，标签与金额仍相符。 |
| □ 把公开网页中的表格整理成 CSV | 122 | 从获准的静态网页副本提取一张表。插入重复表头和缺列行后，有效行数不变，能说明跳过原因。回读 CSV 核对首尾行。 |
| □ 用公开 API 样本练习查询与整理 JSON | 163 | 用获准的本地样本区分空结果、缺字段和请求失败。导出时保留零值，导出行数加缺字段记录数等于输入条数。 |

**复核学习负担。** 「快速上手」含函数、字典记录和异常处理，完整走完比「从零开始」多 40 分钟。请检查有基础的学习者能否跳过已掌握的步骤，直接练习不熟悉的部分。

**语法与月报如何衔接。** 首个预设改为「从零开始，写出第一个 Python 小程序」。第二项「合并 Excel 月报」的四个阶段保持不变。初学者可先练 01～06，再用原包的字典章节理解同义表头映射。已有基础可直接做月报。销售分析和绘图都沿用原包的「列出门店文件」和「读取 Excel」。绘图可直接用汇总表。

## 本机语法演示的可选视频 <a id="syntax-videos"></a>

2026 年 12 月 28 日，用户复核并同意在本机演示中使用下列六个黑马程序员公开分集。[网页](https://github.com/gjdhsvsv/skillpath/blob/main/frontend/src/LessonVideo.vue)只在对应的官方章节可用时展示直达链接，不嵌入播放器。点击后另开哔哩哔哩页面，不发送学习笔记、账号或目标。视频时长只供选看，练习估时与实际学习时间分别记录。

| 学习内容 | 对应章节 | 分集链接 | 视频时长 |
| --- | --- | --- | ---: |
| 运行脚本 | v1-run | [第一个 Python 程序](https://www.bilibili.com/video/BV1qW4y1a7fU?p=7) | 05:08 |
| 变量和数值 | v1-values | [变量](https://www.bilibili.com/video/BV1qW4y1a7fU?p=16) | 12:15 |
| 整理字符串 | v1-text | [字符串的定义和操作](https://www.bilibili.com/video/BV1qW4y1a7fU?p=69) | 22:24 |
| 列表与下标 | v1-lists | [列表的定义语法](https://www.bilibili.com/video/BV1qW4y1a7fU?p=63) | 10:37 |
| 条件判断 | v1-branch | [if 语句](https://www.bilibili.com/video/BV1qW4y1a7fU?p=30) | 10:28 |
| 循环与累计 | v1-loop | [for 循环](https://www.bilibili.com/video/BV1qW4y1a7fU?p=43) | 10:16 |

这些分集作为补充入口，不改变主课排序、章节覆盖率和验收要求，资料库统计仍为 9 份资料、37 章。链接与时长经核对，播放可用性取决于外部站点和网络。

## 逐章复核

[5 份资料](https://github.com/gjdhsvsv/skillpath/blob/main/data/seed/python-v1/resources.json)登记费用均为 0 元。[27 条章节记录](https://github.com/gjdhsvsv/skillpath/blob/main/data/seed/python-v1/resource-items.json)都要求使用电脑，每条预计 10～20 分钟，各做一次共 345 分钟。[配套练习](https://github.com/gjdhsvsv/skillpath/blob/main/data/seed/python-v1/mappings.json)中的第 16、17 项共用一个网址，需分别核对单条件与组合条件。

### Python 入门和进阶

中文。01～06 练习基本语法，07～09 练习复用函数和处理多条记录。03 来自 Python 3.12 标准库实践，其余来自 Python 3.12 入门教程。

| 复核 | 官方章节 | 分钟 | 动手练习与预期结果 |
| --- | --- | ---: | --- |
| □ 01 | [从文件运行脚本](https://docs.python.org/zh-cn/3.12/tutorial/interpreter.html) | 10 | 运行 `first.py` 输出「第一笔」，修改并保存，再运行应显示新标题。 |
| □ 02 | [数字和变量](https://docs.python.org/zh-cn/3.12/tutorial/introduction.html#numbers) | 10 | 单价 12，数量为文本 `"3"`。转成整数再相乘，应输出 36 和整数类型。 |
| □ 03 | [字符串去空白与拆分](https://docs.python.org/zh-cn/3.12/library/stdtypes.html#str.split) | 10 | 把 `" 甲店,15 "` 拆成两项，输出「甲店销售额为 15 元」。 |
| □ 04 | [列表和下标](https://docs.python.org/zh-cn/3.12/tutorial/introduction.html#lists) | 10 | 取 `[12, 0, -3]` 的首尾项，追加 8 后长度为 4、末项为 8。 |
| □ 05 | [if 条件判断](https://docs.python.org/zh-cn/3.12/tutorial/controlflow.html#if-statements) | 12 | 分别输入 −3、0、12，判为负、零、正。零只进入一个分支。 |
| □ 06 | [for 遍历序列](https://docs.python.org/zh-cn/3.12/tutorial/controlflow.html#for-statements) | 15 | 累计 `[12, 0, -3, 8]` 中的非负数，得 3 笔、20 元。空列表应得 0 笔、0 元。 |
| □ 07 | [参数与返回值](https://docs.python.org/zh-cn/3.12/tutorial/controlflow.html#defining-functions) | 15 | 调用总价函数，12 × 3 和 8 × 0 分别返回 36 和 0。 |
| □ 08 | [捕获具体异常](https://docs.python.org/zh-cn/3.12/tutorial/errors.html#handling-exceptions) | 12 | 依次转换 `"10"`、空串和 `"错"`。区分空值和格式错误，后续记录仍可处理。 |
| □ 09 | [逐条处理字典记录](https://docs.python.org/zh-cn/3.12/tutorial/datastructures.html#looping-techniques) | 15 | 交换两条记录中键的书写顺序，门店和金额仍一一对应。 |

### 批量整理文件

中文，Python 3.12 标准库实践。**只在本人单独使用的练习目录中操作副本。** 跟练去掉「草稿_」，目标验收改用两位数字加下划线，检查能否换一条规则独立完成。

| 复核 | 官方章节 | 分钟 | 动手练习与预期结果 |
| --- | --- | ---: | --- |
| □ 10 | [路径、主名与后缀](https://docs.python.org/zh-cn/3.12/library/pathlib.html#pathlib.PurePath.stem) | 10 | 拆出父目录、主名 `01_三月.甲` 和后缀 `.xlsx`，主名中的点保留。 |
| □ 11 | [生成目标路径](https://docs.python.org/zh-cn/3.12/library/pathlib.html#pathlib.PurePath.with_name) | 12 | 预览 `01_甲.xlsx` → `甲.xlsx`。无指定前缀的保留原名，磁盘上暂不改名。 |
| □ 12 | [检查目标是否存在](https://docs.python.org/zh-cn/3.12/library/pathlib.html#pathlib.Path.exists) | 15 | 用 01、02 两份甲店文件验证目标重名，再用 `03_乙.xlsx` 和 `乙.xlsx` 验证已存在的目标。两种冲突都跳过。 |
| □ 13 | [在副本中改名](https://docs.python.org/zh-cn/3.12/library/pathlib.html#pathlib.Path.rename) | 15 | 执行前再查重，仅将 `04_丙.xlsx` 改为 `丙.xlsx`，原件不变。复跑不再改名。 |

### 销售分析与绘图

英文。14～18 来自 pandas 数据清洗与筛选，19～20 来自 Matplotlib 绘图指南。原包的按列名取列与此处的按条件选行分开核对。

| 复核 | 官方章节 | 分钟 | 动手练习与预期结果 |
| --- | --- | ---: | --- |
| □ 14 | [to_numeric 金额转换](https://pandas.pydata.org/docs/reference/api/pandas.to_numeric.html) | 12 | 对 `["10", "错", None, "0"]` 另建数值列，保留原值，指出第 2 项转换失败。 |
| □ 15 | [识别缺失值](https://pandas.pydata.org/docs/user_guide/missing_data.html) | 12 | 对照前后两列的 `isna()`，第 3 项原本为空，第 4 项零金额仍计数。 |
| □ 16 | [布尔索引选行](https://pandas.pydata.org/docs/getting_started/intro_tutorials/03_subset_data.html#how-do-i-filter-specific-rows-from-a-dataframe) | 12 | 对 40、50、60 判断是否至少 50，结果为假、真、真。用 `loc` 取到 50 和 60。 |
| □ 17 | [组合条件与括号](https://pandas.pydata.org/docs/getting_started/intro_tutorials/03_subset_data.html#how-do-i-filter-specific-rows-from-a-dataframe) | 15 | 甲 40、乙 50、甲 60。「甲店且至少 50」取 1 行，改为「或」取 3 行。 |
| □ 18 | [按门店分组汇总](https://pandas.pydata.org/docs/getting_started/intro_tutorials/06_calculate_statistics.html) | 15 | 甲店 40 和 60、乙店 50。甲 2 笔共 100 元，乙 1 笔 50 元，合计 150 元。 |
| □ 19 | [绘制柱状图](https://matplotlib.org/stable/api/_as_gen/matplotlib.pyplot.bar.html) | 15 | 画出甲店 100 元、乙店 50 元两根柱，标签正确，能指出甲店多 50 元。 |
| □ 20 | [标注与保存图片](https://matplotlib.org/stable/users/explain/quick_start.html) | 10 | 用 `fig.savefig` 保存 PNG，重开检查图名、门店、金额单位和边界。 |

### 网页表格与公开 API 样本

中文。21 来自 MDN 网页表格指南，22～27 来自 Python 3.12 标准库实践。只使用获准的静态网页副本和本地响应样本，练习不发送请求。两个目标共用第 27 项 CSV 练习。

| 复核 | 官方章节 | 分钟 | 动手练习与预期结果 |
| --- | --- | ---: | --- |
| □ 21 | [表格元素与单元格](https://developer.mozilla.org/zh-CN/docs/Web/HTML/Reference/Elements/table) | 12 | 凭表题找到目标表，指出表头、首行和各列。 |
| □ 22 | [HTMLParser 提取行列](https://docs.python.org/zh-cn/3.12/library/html.parser.html) | 20 | 只提取目标表，按表头生成字典，记录重复表头和异常行的行号。 |
| □ 23 | [urlencode 查询参数](https://docs.python.org/zh-cn/3.12/library/urllib.parse.html#urllib.parse.urlencode) | 10 | 将「上海」和「月报 甲」编码再解码，中文与中间的空格均保留。 |
| □ 24 | [响应与错误](https://docs.python.org/zh-cn/3.12/library/urllib.request.html#urllib.request.urlopen) | 12 | 区分有数据的 200、无结果的 200、404 和超时。能说明何时解析，何时提示无结果或失败。 |
| □ 25 | [json.loads 解析文本](https://docs.python.org/zh-cn/3.12/library/json.html#json.loads) | 12 | 从 `{"rows":[{"id":1,"amount":0}]}` 定位记录，区分 `rows` 为空列表和缺少该字段。 |
| □ 26 | [dict.get 读取字段](https://docs.python.org/zh-cn/3.12/library/stdtypes.html#dict.get) | 15 | 核对两条记录，保留各自编号。`amount=0` 是有效值，只标记缺少金额字段的记录。 |
| □ 27 | [按字典写入和读回 CSV](https://docs.python.org/zh-cn/3.12/library/csv.html#csv.DictWriter) | 12 | 按编号、门店、金额写入两行 UTF-8 数据，含英文逗号的店名读回仍占一列。 |
