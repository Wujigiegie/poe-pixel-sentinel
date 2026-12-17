# OCR 图像预处理调研 · 阶段 0（WinRT 链路零依赖优化）

- 记录时间：2026-12-16
- 涉及程序：`D:\Tools\PoePixelSentinel\poe_pixel_sentinel.py`
- 状态：**仅调研与方案准备，代码未改、未新增任何依赖**
- 路线定位：阶段 0 = 只优化现有 Windows 自带 WinRT OCR 的图像预处理；不引入新引擎。若阶段 0 后仍不够，再走阶段 1（隔离环境评估 RapidOCR ONNX）。
- 现有依赖实测：runtime 内 `numpy 2.5.5`、`Pillow 13.0.0`；**无 opencv、无 scipy**。本方案全部用 PIL + numpy 实现。

---

## 一、现状代码（已读源码核对）

`ocr_preprocess(img)`（约 688 行）当前流水线只有三步：

1. 按宽度选倍率：`w < 300 → 3x`，否则 `2x`，LANCZOS 放大；
2. 灰度；
3. `ImageOps.autocontrast(cutoff=1)` 对比度拉伸。

`ocr_pil_image(img, loop, invert=False)` 在此之上支持一次反相（`ImageOps.invert`），正相读不出时由调用方触发反相重试。

**现状缺失的环节**：降噪、二值化（Otsu / 自适应）、锐化、形态学、按字高定倍率、正反相择优。

实测暴露的问题：游戏 HUD 数字 `5,856` 被读成 `S856'`——5 误识为 S、逗号丢失。属于小字号 + 彩色/花字背景下 WinRT 识别不稳，判定层（token 精确/包含）已经改完，不在这一层。

---

## 二、通用预处理流水线（多来源交叉一致）

顺序为业界文档与学术实践的通行链路，本工具按自身场景裁剪：

| 序 | 步骤 | 作用 | 本工具现状 | 来源性质 |
|---|---|---|---|---|
| 0 | ROI 裁剪 | 固定区域只留目标文字 | 已有（区域固定） | — |
| 1 | 灰度化 | 去掉颜色通道，再做阈值 | 已有 | 通用 |
| 2 | 放大到足够字高 | 小字识别率低，需放大到引擎可读高度 | 部分有（按宽度定倍率） | 官方 + 社区 |
| 3 | 降噪 | 去压缩斑点/噪点，避免被读成标点 | **缺** | 通用 |
| 4 | 对比度拉伸 | 拉开字与背景的灰度差 | 已有（autocontrast） | 通用 |
| 5 | 二值化 | 纯黑白分离字与背景，降低背景干扰 | **缺** | 通用核心步骤 |
| 6 | 锐化（Unsharp Mask） | 强化笔画边缘，改善模糊字形 | **缺** | 学术 + 工程实践 |
| 7 | 形态学（开/闭运算、腐蚀/膨胀） | 去孤立噪点、补字内小孔、调笔画粗细 | **缺（可选开关）** | 通用 |
| 8 | 反相处理 | 适配引擎偏好的深字浅底 | 有（单次反相重试） | 通用 |
| 9 | 去倾斜/校正 | 纠正旋转、透视 | **不做**（正截固定区域，基本不斜） | 文档建议 |

### 2.1 字高与倍率（步骤 2）

- 微软新版文本识别文档明确：**难以辨认或尺寸过小的字符会产生不准确结果**；未给统一像素下限。〔已查证：Microsoft Learn 官方文档〕
- Azure Computer Vision OCR 的量化下限：1024×768 图上文字最低字高约 12px（≈150 DPI 下 8pt 字）。〔已查证：Microsoft Learn，属 Azure 服务口径，供参考〕
- Tesseract 社区实践：文字约 **30px 高**效果最好；区域宁松勿紧，裁得太紧反而更差。〔一方社区实践，非官方强制值〕
- 落地建议：倍率不再只按宽度判断，改为按**预估字高**放大到约 28–32px 高；同时读取引擎 `MaxImageDimension` 做上限保护，避免图过大。倍率过小字高不足，过大会把噪声一起放大。

### 2.2 降噪（步骤 3）

- 轻量高斯模糊（半径约 0.6–1.0）或 3×3 中值滤波，去除压缩斑点与孤立噪点；这些噪点容易被误读成逗号、撇号等标点。〔已查证：Tesseract 官方质量文档、OpenCV 社区实践〕
- **不要强降噪**：会抹掉细笔画，导致细字断裂。

### 2.3 二值化（步骤 5，本阶段核心新增）

两种主流阈值法：

- **Otsu 全局阈值**：光照均匀、背景平整时首选；按灰度直方图自动选一个全局阈值。〔已查证：Tesseract 官方文档；Otsu 为经典全局方法〕
- **自适应阈值（局部高斯/均值）**：渐变背景、阴影、光照不均时优于固定阈值；局部窗口（block size，奇数）约 11–25，常数 C 约 2。〔已查证：ancisoft Tesseract 游戏截图教程、document-preprocessor PyPI 文档；参数为经验值，需按图微调〕

深底亮字场景：先判断背景明暗，必要时按"反相后再二值化"处理（等价于 THRESH_BINARY_INV）。

### 2.4 锐化（步骤 6）

- Unsharp Mask（UnsharpMask）：半径 1.0–1.5、强度 1.0–1.5、阈值 0，强化笔画边缘。〔已查证：arXiv 1509.03456 预处理方法研究；PIL 内置该滤波器〕
- 风险：锐化过度会在笔画外产生晕边，反而引入假笔画；必须小步参数验证。

### 2.5 形态学（步骤 7，可选）

- 开运算（先腐蚀后膨胀）：去掉孤立噪点；
- 闭运算（先膨胀后腐蚀）：填补字内小孔；
- 腐蚀/膨胀：微调笔画粗细（粗字收细、细字补粗）。〔已查证：Tesseract 官方文档、山东电子学会 PaddleOCR 实践论文〕
- 本工具是小 ROI、单行数字/单词，多数场景用不上；留作可开关的可选档，不进默认链路。

### 2.6 反相（步骤 8）

- Tesseract 4.x/5 偏好**深字浅底**；白字深底的 HUD 建议反相后再喂引擎。〔已查证：Tesseract 官方文档〕
- WinRT 未对反相做强制要求；但深底亮字可**正反两版各跑一次**，取 token 更完整、结果更可靠的一版。现状是"正相读空才反相"，可评估升级为"正反相都试、择优"。

---

## 三、游戏 HUD 专项经验（深色底 + 亮色字 + 彩色描边/渐变）

来自游戏实时 OCR 的工程实例与论文，与本工具场景最贴近：

1. **压背景、留字符**：深底亮字 + 彩描边时，把非近白像素压成黑、只保留近白字符，得到纯黑白图，再放大约 3×，轻微模糊平滑边缘。〔一方工程实践：OpenCV 论坛 LCD 仪表识别实例、MAS 游戏 bot 文档〕
2. **渐变/不均光照用自适应阈值**，固定阈值容易把彩描边误判成字或把字吃掉。〔已查证：ancisoft 游戏截图 OCR 教程〕
3. **区域跑偏是垃圾结果首因**：ROI 对齐受显示器分辨率、DPI 缩放、游戏内 HUD 缩放影响；环境变了要重新框选。〔一方实践：PowerAim / MAS 排障清单〕
4. **字符白名单是 Tesseract 概念**：可限定只识别 `0-9.-`；WinRT 引擎不支持字符白名单。本工具的字符过滤放在后处理 token 层（已实现），不依赖引擎白名单。
5. 学术/工程案例对照：古籍 OCR 案例中，灰度 → 对比度 → 二值化 → 高斯滤波预处理后，识别准确率由约 8.6% 提升到约 57.5%（同模型、同数据）。〔已查证：上海图书馆技术报告 PDF；说明预处理收益显著，但绝对数字不可直接套到游戏 HUD〕

---

## 四、性能实测（2026-12-16，便携 runtime 内微基准）

测试条件：模拟真实 ROI `78×40`（组2 区域），放大 3× 后 `234×120`；随机噪声图，预热后 500 次取平均。

### 4.1 各分步耗时

| 步骤 | 耗时（ms/帧） |
|---|---|
| resize 3×（LANCZOS） | 0.186 |
| 灰度 | 0.015 |
| autocontrast | 0.040 |
| GaussianBlur 0.8 | 0.153 |
| Otsu 二值化 | 0.141 |
| UnsharpMask 锐化 | 0.182 |

### 4.2 整链路对比

| 链路 | 耗时（ms/帧） |
|---|---|
| 现状（放大 + 灰度 + 对比度） | 0.249 |
| B 标准档（降噪 + 对比度 + Otsu + 锐化） | 0.770 |

**增量约 0.52 ms/帧**。对照检测间隔 800ms，预处理增量占比约 0.06%，可忽略。

### 4.3 结论与边界

- 预处理只作用在小 ROI，像素量极小，PIL/numpy 操作均为亚毫秒级；**单帧真正的耗时大头是 WinRT 引擎识别（`recognize_async`），不是预处理**。
- B 档默认链路增量 <1ms；C 档的自适应阈值、形态学在小图上仍为毫秒内，代价略高于 Otsu，但不进默认链路。
- 基准用随机噪声图；真实游戏图（平滑/渐变背景）耗时与之接近或略低。引擎识别耗时未纳入本基准（属 WinRT 调用），它是固定大头，预处理增量相对它很小。
- 风险点：若将来把 ROI 放得很大、倍率拉很高，预处理耗时会随像素量上升；当前单行小区域场景不会触发。

---

## 五、依赖边界与可实现性

| 能力 | 实现手段（零新增包） |
|---|---|
| 灰度 / 对比度 / 反相 | PIL `ImageOps.grayscale / autocontrast / invert` |
| 放大 | PIL `Image.resize`（LANCZOS / BICUBIC） |
| 降噪 | PIL `ImageFilter.GaussianBlur / MedianFilter` |
| 锐化 | PIL `ImageFilter.UnsharpMask` |
| Otsu 二值化 | numpy 灰度直方图手写（几十行内） |
| 自适应阈值 | numpy 积分图 / 局部均值手写 |
| 二值形态学 | numpy 手写腐蚀/膨胀 |
| 引擎上限保护 | 读取 WinRT `OcrEngine.MaxImageDimension` |

结论：**阶段 0 不需要 pip 安装任何东西**，现有 numpy + Pillow 足够覆盖上述全部环节。

---

## 六、拟落地的档位设计（待拍板，未实施）

建议把预处理做成可选档位，避免一套参数打天下：

| 档位 | 链路 | 适用 |
|---|---|---|
| A 现状 | 放大 → 灰度 → autocontrast | 清晰印刷、高对比场景，作为回退 |
| B 标准（建议默认） | 放大 → 灰度 → 轻降噪 → 对比度 → Otsu 二值化 → 轻度锐化 | 游戏 HUD 单行数字/字母/汉字的多数场景 |
| C 激进（可选） | B + 自适应阈值 + 形态学开关 | 渐变背景、噪点重的区域 |

配套建议：

- **反相策略**：默认正相优先；正相为空/异常再反相；可选"正反相都跑、择优"。
- **"测一次"面板**：展示当前预处理档位、切出的 token 列表；必要时保存中间预处理图（二值化后的图），便于对比不同档位效果。
- **参数小步验证**：倍率、阈值、锐化强度先用真实样本逐个调，不一次性写死。

---

## 七、已知风险与边界

1. **二值化阈值不当**会抹掉细笔画、逗号、小数点（本次 `5,856` 丢逗号即可能与此相关）；阈值法需按真实图校准。
2. **锐化过度**产生晕边与假笔画；降噪过强抹细笔画。两者都要克制。
3. **倍率两难**：过小字高不足，过大放大噪声；需按字高而非宽度定倍率。
4. **灰度损失颜色信息**：本工具只需要读字，不辨色，可接受；若将来要按颜色判断状态，不能走灰度链路。
5. **预处理有上限**：它改善的是"输入质量"，替代不了引擎模型本身的能力。阶段 0 之后若仍有系统性误识，再评估阶段 1 的本地引擎（RapidOCR ONNX）。
6. 本工具不做去倾斜（固定正截区域）；若后续支持斜截区域再补。

---

## 八、待拍板项

| 编号 | 问题 | 建议 |
|---|---|---|
| 1 | 是否按 **B 标准档**作为默认落地（降噪 + Otsu + 轻锐化），A/C 保留为开关？ | 是，B 起步 |
| 2 | 反相是否升级为"正反相都跑、择优"？ | 先保留现有"空了才反相"，B 档验证后再定 |
| 3 | "测一次"是否加预处理档位选择 + 保存中间图便于对比？ | 建议加，便于调参 |
| 4 | 能否提供真实失败裁剪样本（如 `5,856 → S856'` 那一帧）做量化对比？ | 有样本才能验证各档准确率提升 |

---

## 九、参考来源

**官方 / 一手文档**

- Microsoft Learn — Get started with text recognition (OCR) in the Windows App SDK：https://learn.microsoft.com/en-ca/windows/ai/apis/text-recognition
- Microsoft Learn — OcrEngine 类 (Windows.Media.Ocr)：https://learn.microsoft.com/zh-cn/uwp/api/windows.media.ocr.ocrengine?view=winrt-26100
- Microsoft Learn — Azure Computer Vision OCR 输入要求（最低字高）：https://learn.microsoft.com/tr-tr/Azure/ai-services/computer-vision/overview-ocr
- Tesseract 官方 — Improving the quality of the output（二值化/降噪/膨胀腐蚀/反相/去倾斜）：https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html
- PaddleOCR 官方 — Text Recognition 数据与预处理：http://www.paddleocr.ai/main/en/version2.x/ppocr/model_train/recognition.html
- PaddleOCR 3.0 Technical Report（arXiv 2507.05595，预处理模块定位）：https://arxiv.org/pdf/2507.05595
- document-preprocessor PyPI（Otsu / 自适应高斯阈值 / 形态学后处理）：https://pypi.org/project/document-preprocessor/

**工程实践 / 学术**

- arXiv 1509.03456 — OCR Accuracy Improvement through a Novel Pre-processing Approach（局部亮度对比 → 灰度 → Unsharp Mask → 全局二值化）：https://arxiv.org/pdf/1509.03456v1.pdf
- OpenCV 论坛 — Improving Quality of PyTesseract OCR Output（深底亮字 ROI 压黑白 + 放大 3× + 反相实例）：https://forum.opencv.org/t/improving-quality-of-pytesseract-ocr-output/9076/4
- ancisoft — How to OCR Video Game Screenshots with Tesseract（自适应阈值 + 降噪步骤）：https://www.ancisoft.com/blog/what-s-the-best-way-to-ocr-as-much-text-as-possible-from-video-game-screenshots/
- MAS Docs — OCR text reading（游戏 bot 深底亮字预处理选型）：https://automationmacro.com/pt-BR/docs/guides/ocr-text-reading
- 上海图书馆 — 基于深度学习的古籍文字检测与识别算法报告（预处理前后准确率对照）：https://opendata.library.sh.cn/2025/download/docs/2023/share/08-%E5%9F%BA%E4%BA%8E%E6%B7%B1%E5%BA%A6%E5%AD%A6%E4%B9%A0%E7%9A%84%E5%8F%A4%E7%B1%8D%E6%96%87%E5%AD%97%E6%A3%80%E6%B5%8B%E4%B8%8E%E8%AF%86%E5%88%AB%E7%AE%97%E6%B3%95.pdf
- 山东电子学会 — PaddleOCR 实践论文（灰度→降噪→二值化→膨胀腐蚀→自适应阈值流程）：https://www.sdie.org.cn/staticjt/upload/file/20250804/1754276660885027.pdf
- ACM Q3Vision — 游戏状态重建的 HUD 裁剪 + OCR + 数值后处理流水线：https://dl.acm.org/doi/10.1145/3793811.3793821

---

## 十、预处理算子依据、可调参数与 WinRT API 边界（2026-12-16 补查一手文档）

### 10.1 结论先行

- 本工具用到的预处理算子**全部可本地离线实现**：放大/灰度/降噪/对比度/锐化都是已装入 runtime 的 Pillow 内置滤波，二值化用 numpy 手写；全程不联网、不发图到第三方。
- 每个算子都有官方 API 文档或经典学术出处，**不是凭名词主观臆断**；参数都有明确可调项（见 10.2）。
- 必须区分两层：**算子本身有文档依据**；而本工具取的具体数值（radius 0.8/1.0、percent 100、cutoff 1）是克制的工程经验值，**5 张样本未证明为最优**，需要在真实游戏 ROI 上实测标定。

### 10.2 算子溯源与可调参数（Pillow 13 / numpy，本地库）

| 算子 | 本地实现 | 官方定义 / 出处 | 可调参数 |
|---|---|---|---|
| 放大 | `Image.resize(..., Image.LANCZOS)` | Pillow `Image.resize`；插值可选 LANCZOS / BICUBIC / BILINEAR | 倍率、插值方法 |
| 灰度化 | `ImageOps.grayscale(img)` | Pillow `ImageOps.grayscale`，转 L 灰度图，无参 | — |
| 高斯降噪 | `ImageFilter.GaussianBlur(radius=0.8)` | Pillow 内置，扩展盒滤波近似高斯核；`radius` 为高斯核标准差（像素） | `radius`（0=不模糊） |
| 对比度拉伸 | `ImageOps.autocontrast(g, cutoff=1)` | Pillow 内置：统计直方图，去掉两端 `cutoff` 百分比最暗/最亮像素，重映射到 0–255 | `cutoff`（两端截断百分比） |
| 锐化 Unsharp Mask | `ImageFilter.UnsharpMask(radius=1.0, percent=100, threshold=0)` | Pillow 内置；公式 `锐化 = 原图 + (原图 − 模糊图) × percent`，差值小于 `threshold` 的区域不锐化 | `radius` 模糊半径、`percent` 锐化强度%、`threshold` 最小亮度差 |
| 二值化 Otsu | numpy 按灰度直方图手写（类间方差最大化） | 出处：Nobuyuki Otsu, *A Threshold Selection Method from Gray-Level Histograms*, IEEE Trans. SMC 9(1):62–66, 1979, DOI 10.1109/TSMC.1979.4310076。**Pillow 无内置 Otsu**，OpenCV 才有 `cv2.threshold(..., THRESH_OTSU)` | 阈值由算法按直方图自动选出；本工具未在主程序启用硬二值化 |

> Pillow 滤波源码/参数以官方文档为准：`ImageFilter` https://pillow.readthedocs.io/en/stable/reference/ImageFilter.html ；`ImageOps` https://pillow.readthedocs.io/en/stable/reference/ImageOps.html 。

### 10.3 WinRT OcrEngine 官方 API 边界（已查 Microsoft Learn 类页与 RecognizeAsync 页）

`Windows.Media.Ocr.OcrEngine` 对外只暴露以下成员：

- **方法**：`RecognizeAsync(SoftwareBitmap)`、`TryCreateFromLanguage(Language)`、`TryCreateFromUserProfileLanguages()`、`IsLanguageSupported(Language)`。
- **属性**：`AvailableRecognizerLanguages`、`MaxImageDimension`、`RecognizerLanguage`。

**已查证的边界**：

1. 官方 API 面里**没有任何图像预处理接口**（无降噪、二值化、锐化、放大、反相、去倾斜）。
2. `RecognizeAsync` 只要求输入是未压缩 `SoftwareBitmap`；文档未规定必须灰度/特定像素格式，也未公开引擎内部是否再做归一化。
3. 类页 Remarks 与方法页**均未提供预处理或图像质量指南**。

**结论**：我们做的预处理属于"喂图之前的外部图像处理"，其依据是通用 OCR 工程实践（Tesseract 官方 ImprovingQuality、arXiv 1509.03456 预处理研究、经典图像滤波），**不是微软针对 WinRT OCR 给出的官方建议**。微软老版 `Media.Ocr` 与新版 Windows App SDK `TextRecognizer`（NPU 加速）是两套 API，后者文档不能直接套到前者。

### 10.4 已查证 vs 经验值（避免越界表述）

- **已查证**：上述算子存在、参数定义、Pillow 本地实现、WinRT API 成员清单与"无预处理接口"这一边界。
- **工程经验值（未在足量样本标定）**：降噪 `radius 0.8`、锐化 `radius 1.0 / percent 100 / threshold 0`、对比度 `cutoff 1`；这些取值偏克制，实测若出现笔画发糊、晕边或假笔画，应回退参数或切回 `current` 档。
- **仍存缺口**：WinRT 引擎内部的字高/对比度容忍区间未公开；5 张样本不足以标定最优参数，需更多真实失败 ROI 扩样。

---

## 十一、预处理参数实时预览可行性（2026-12-16 评估）

### 11.1 结论

**可行。** 预处理是纯本地 Pillow/numpy 滤波，单帧亚毫秒级（微基准：现状 0.249ms/帧，B 标准档 0.770ms/帧），在主线程随滑块拖动重算并刷新小图，性能可跟手；不依赖联网，不影响后台 800ms 轮询线程。

### 11.2 已核实的技术依据

- **滑块**：`ctk.CTkSlider(from_, to, number_of_steps, command=cb)`，回调 `cb(value)` 直接收到当前值；取值 `get()`、设值 `set()`。〔已查证：CustomTkinter 官方文档 / PyPI〕
- **图片刷新**：`CTkLabel.configure(image=ctk_image)` 动态替换；必须保留 PhotoImage/CTkImage 引用，否则被 GC 回收后 Label 变空白。主程序现有 `self._preview_photo` + `_fit_image` 正是这个模式，可直接复用。
- **底图复用**：现有 `self._last_img` 保存最近一次抓取的原始 ROI（未预处理）；参数拖动时对**同一帧底图**重跑预处理管线，底图不变、只变参数效果，对比最直观。

### 11.3 建议方案（待拍板后实施）

1. 把 `ocr_preprocess(img)` 改为接收参数字典 `ocr_preprocess(img, params)`，线上 worker 链路与界面预览**共用同一函数**，保证"预览看到的就是引擎实际吃到的图"。
2. 预览刷新：取 `self._last_img` → 按当前滑块参数跑预处理 → `_fit_image` 刷新 `lbl_preview`；滑块 `command` 触发刷新，必要时用 `after(20–30ms)` 合并拖动事件防抖。
3. 拟提供参数（默认值 = 现经验值，范围可在实现时微调）：
   - 降噪 radius：0–2.0，步长 0.1，0 = 关闭；
   - 对比度 cutoff：0–5，步长 0.5；
   - 锐化 percent：0–200，步长 10，0 = 关闭；锐化 radius 固定 1.0；
   - 二值化（Otsu）：开关，**默认关**（样本 2 有丢末位笔画回退先例），仅作可预览选项。
4. 控件仅在 **OCR 模式**出现；template / hp 模式维持原布局（沿用既有方向按钮分流口径）。
5. 预览旁可同时显示当前帧 OCR 原文 / tokens（现有 `_ocr_done` 已有展示），便于对照"图变了 → 识别是否变好"。

### 11.4 风险与边界

- 实时预览只反映**图像预处理后的外观**，不等于识别结果一定改善；最终仍以引擎读出的文本为准。
- 若拖动时主线程刷新跟不上，先加 `after` 防抖；预处理本身不是瓶颈。
- 参数是否持久化到 `ocr_trigger_config.json` 待拍板：可先存本次会话内存；若落盘则新增可选键，旧配置缺省回退默认值，**不改既有键名**（mode/match_dir/target/threshold/edge/interval/cooldown/trigger_key）。

---

## 十二、真机两轮实测对比（2026-12-17，源码测试版）

> 背景：用户反馈"加滑块有点变卡"。为定位瓶颈，worker 后台 OCR 分支拆三段计时（截图 `_grab_region` / 预处理 `ocr_preprocess` / 引擎识别 `_ocr_png_bytes`，反相重试单独计时），计时行挂「记录命中明细」verbose 开关，每 30 轮写一行。在同一游戏画面、同一区域（组 2，目标 6，未出现触发，interval 800ms）下，分别跑轻量档与增强档对照。

### 12.1 两档配置

- **轻量档（`enabled=false`，默认）**：放大 → 灰度 → autocontrast(cutoff=1.0)；不降噪、不锐化、不二值化。即阶段 0 之前已验证可用的旧版链路。
- **增强档（`enabled=true`）**：降噪 radius 1.4 → autocontrast cutoff 3.5 → UnsharpMask 120%（radius 1.0）→ Otsu 二值化开。

### 12.2 三段耗时对照（单位 ms，均值 / 中位 / 范围）

| 环节 | 轻量档（n=11） | 增强档（n=10） | 增量 |
|---|---|---|---|
| 截图（ImageGrab GDI） | 46.1 / 46.0 / 41.0–54.4 | 47.7 / 49.4 / 39.7–54.5 | +1.6，波动范围内 |
| **预处理** | **0.3 / 0.3 / 0.2–0.3** | **0.9 / 0.9 / 0.8–1.0** | **+0.6 / 帧** |
| 引擎识别（WinRT） | 16.6 / 16.5 / 14.7–19.0 | 15.2 / 15.5 / 2.8–24.3 | 基本持平，波动大 |
| 反相重试 | 1 次 / 17.0 | 1 次 / 2.6 | 偶发 |

触发按键：轻量 100 次 / 增强 108 次；OCR 空文本：轻量 54 / 增强 36（两轮时长与画面条件不同，样本小，不据此判定准确率高低）。

### 12.3 实测结论

1. **预处理不是卡顿源**：增强链路每帧只多付约 0.6ms，在 800ms 轮询间隔里占比不到 0.1%；后台 OCR 链路两版几乎无差别。
2. **耗时主体始终是截图（约 48ms，占七成）和引擎识别（约 15ms，占两成多）**，两段开不开预处理都一样。要降延迟，方向在截图方式（可评估区域 BitBlt 替代整屏 ImageGrab）与引擎选型，不在预处理滑块。
3. **准确率未见稳定提升**：增强档样本中未再出现形近字误识（轻量档出现过 `乙`），但有 `5,99` 丢末位、`6,4611` 多位；与 5 样本 A/B 结论一致——Otsu 硬二值化是双刃剑。样本量过小，不下"预处理更准"的定论。
4. 用户主观"加滑块变卡"，更可能来自**拖动滑块时实时预览图的主线程 GUI 重绘**，而非后台识别链路；后台链路已被分帧计时证明是轻的。

### 12.4 定稿方案（已落地源码）

- 预处理总开关 `ocr_prep.enabled`，**默认 false**：关=轻量旧版链路；开=降噪/对比度/锐化/Otsu 可调增强链路。
- 关闭时滑块盒与二值化复选框**保留可见但置灰不可点**；开启后才解除置灰。
- 参数持久化到配置 `ocr_prep`（enabled / denoise / contrast / sharpen / binarize），重启保留；旧配置缺省回退默认。
- 分帧计时日志随 verbose 开关，每 30 轮一行；仅用于排障，不增加常驻开销。
- 未新增任何第三方依赖；纯本地 Pillow/numpy/WinRT。
