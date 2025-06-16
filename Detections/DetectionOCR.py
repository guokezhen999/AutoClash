from PIL import Image, ImageOps
import pytesseract
from pytesseract import Output
import os
import re
from pathlib import Path

from Detections.DetectionTarget import findTemplateMulti

def checkTextInRelativeRegion(imagePath, relativeRegionCoords, targetText, language='chi_sim'):
    """
    检查图片指定相对区域内是否包含目标中文文字。
    Args:
        imagePath (str): 图片文件的完整路径。
        relativeRegionCoords (tuple): 一个包含四个浮点数的元组 (relX1, relY1, relX2, relY2)，
                                      代表区域左上角和右下角相对于图片尺寸的比例。
                                      每个值都应在 0.0 到 1.0 之间。
                                      例如: (0.1, 0.2, 0.4, 0.5) 表示
                                      左上角在图片宽度 10%、高度 20% 的位置，
                                      右下角在图片宽度 40%、高度 50% 的位置。
        targetText (str): 要查找的目标中文字符串。
        language (str, optional): Tesseract 使用的语言包 ('chi_sim' 或 'chi_tra')。
                                   默认为 'chi_sim'。
    Returns:
        tuple: 返回一个元组 (bool, str)。
               第一个元素 (bool): 如果在指定区域内找到了目标文字，则为 True，否则为 False。
               第二个元素 (str): OCR 识别出的该区域内的原始文本。
    """
    try:
        # 1. 加载图片
        img = Image.open(imagePath)
        imgWidth, imgHeight = img.size
        # 2. 验证相对坐标的有效性
        relX1, relY1, relX2, relY2 = relativeRegionCoords
        # 3. 将相对坐标转换为绝对像素坐标
        x1 = int(relX1 * imgWidth)
        y1 = int(relY1 * imgHeight)
        x2 = int(relX2 * imgWidth)
        y2 = int(relY2 * imgHeight)
        absoluteCoords = (x1, y1, x2, y2)
        # 4. 根据绝对坐标裁剪图片区域
        croppedImage = img.crop(absoluteCoords)
        # 5. 使用 Tesseract 进行 OCR 识别
        customConfig = f'-l {language} --oem 3 --psm 6'
        detectedText = pytesseract.image_to_string(croppedImage, config=customConfig)
        # 清理识别结果和目标文本
        cleanedDetectedText = "".join(detectedText.split())
        cleanedTargetText = "".join(targetText.split())
        print(f"在区域 {absoluteCoords} (相对: {relativeRegionCoords}) 识别到的原始文本: \n---\n{detectedText}\n---")
        print(f"清理后的识别文本: {cleanedDetectedText}")
        print(f"清理后的目标文本: {cleanedTargetText}")
        # 6. 检查目标文字是否存在
        if cleanedTargetText in cleanedDetectedText:
            print(f"成功：在区域 {absoluteCoords} 找到了文字 '{targetText}'。")
            return True, detectedText
        else:
            print(f"失败：在区域 {absoluteCoords} 未找到文字 '{targetText}'。")
            return False, detectedText
    except FileNotFoundError:
        errorMessage = f"错误：无法找到图片文件 '{imagePath}'。"
        print(errorMessage)
        return False, errorMessage
    except pytesseract.TesseractNotFoundError:
        # (错误信息同上一个版本)
        errorMessage = ("错误：Tesseract 未安装或未在系统 PATH 中找到。\n"
                        "请确保已安装 Tesseract OCR (https://github.com/tesseract-ocr/tesseract)。\n"
                        "在 macOS 上，可尝试 'brew install tesseract tesseract-lang'。\n"
                        "如果已安装但仍报错，请在代码开头取消注释并设置 'tesseractExecutablePath'。")
        print(errorMessage)
        return False, errorMessage
    except Exception as e:
        errorMessage = f"处理图片或 OCR 时发生未知错误：{e}"
        print(errorMessage)
        return False, errorMessage

def findAllTextInRelativeRegion(imagePath, relativeRegion=(0.0, 0.0, 1.0, 1.0), lang='chi_sim', minConfidence=50,
                                reverse=False):
    """
    在图片指定的相对区域内查找所有文字，并返回它们在原始图片中的位置坐标。
    Args:
        imagePath (str): 图片文件的路径。
        relativeRegion (tuple): 定义区域的元组 (startX, startY, endX, endY)，
                                其中每个值是 0.0 到 1.0 之间的浮点数，
                                代表相对于图片宽度/高度的比例。
                                例如 (0.1, 0.1, 0.9, 0.5) 表示从左上角 10%、10%
                                到右下角 90%、50% 的区域。
        lang (str, optional): Tesseract 使用的语言。默认为 'eng'。
                                中文使用 'chi_sim'。
        minConfidence (int, optional): 识别结果的最低置信度阈值 (0-100)。默认为 50。
    Returns:
        list[dict]: 包含找到的文字信息的列表。每个字典包含：
                    'text': 识别到的文字块。
                    'original_left': 边界框在 *原始图片* 中的左上角 x 坐标。
                    'original_top': 边界框在 *原始图片* 中的左上角 y 坐标。
                    'width': 边界框宽度。
                    'height': 边界框高度。
                    'confidence': 识别的置信度。
                    'original_center_x': 边界框在 *原始图片* 中的中心 x 坐标。
                    'original_center_y': 边界框在 *原始图片* 中的中心 y 坐标。
        如果找不到图片、区域无效或区域内未识别到文字，则返回空列表。
    """
    foundItems = []
    if not os.path.exists(imagePath):
        print(f"错误：图片文件未找到 -> {imagePath}")
        return foundItems
    if not (isinstance(relativeRegion, (list, tuple)) and len(relativeRegion) == 4 and
            all(0.0 <= val <= 1.0 for val in relativeRegion)):
        print(f"错误：无效的相对区域格式或值。应为 (startX, startY, endX, endY)，值在 0.0 到 1.0 之间。收到: {relativeRegion}")
        return foundItems
    startXRel, startYRel, endXRel, endYRel = relativeRegion
    try:
        # 打开图片
        img = Image.open(imagePath)
        if reverse:
            img = img.convert('RGB')
            img = ImageOps.invert(img)
        imgWidth, imgHeight = img.size
        # 计算绝对像素坐标
        # 使用 int() 转换为像素，确保是整数
        absStartX = int(imgWidth * startXRel)
        absStartY = int(imgHeight * startYRel)
        absEndX = int(imgWidth * endXRel)
        absEndY = int(imgHeight * endYRel)
        # 确保坐标有效 (start < end) 且在图像范围内
        absStartX = max(0, absStartX)
        absStartY = max(0, absStartY)
        absEndX = min(imgWidth, absEndX)
        absEndY = min(imgHeight, absEndY)
        if absStartX >= absEndX or absStartY >= absEndY:
            print(f"错误：计算得到的绝对区域无效或尺寸为零。区域: ({absStartX}, {absStartY}, {absEndX}, {absEndY})")
            return foundItems
        # 定义裁剪框 (left, upper, right, lower)
        cropBox = (absStartX, absStartY, absEndX, absEndY)
        # print(f"原始尺寸: ({imgWidth}, {imgHeight}), 裁剪框: {cropBox}") # 调试信息
        # 裁剪图片
        croppedImg = img.crop(cropBox)
        # croppedImg.save("debug_cropped_image.png") # 可以取消注释来保存裁剪的图片，方便调试
        # 对裁剪后的图片进行 OCR'
        customConfig = f'-l {lang} --oem 3 --psm 6'
        data = pytesseract.image_to_data(croppedImg, output_type=Output.DICT, config=customConfig)
        # print(data) # 调试信息
        numItems = len(data['text'])
        for i in range(numItems):
            try:
                confidence = int(data['conf'][i])
            except ValueError:
                continue # 跳过置信度无效的块
            recognizedText = data['text'][i].strip()
            # 检查置信度和文本是否为空
            if confidence >= minConfidence and recognizedText:
                # 获取在 *裁剪后* 图片中的坐标和尺寸
                cropLeft = data['left'][i]
                cropTop = data['top'][i]
                width = data['width'][i]
                height = data['height'][i]
                # 将坐标转换回 *原始* 图片的坐标系
                originalLeft = cropLeft + absStartX
                originalTop = cropTop + absStartY
                # 计算在 *原始* 图片中的中心点
                originalCenterX = originalLeft + width // 2
                originalCenterY = originalTop + height // 2
                itemInfo = {
                    'text': recognizedText,
                    'original_left': originalLeft,
                    'original_top': originalTop,
                    'width': width,
                    'height': height,
                    'confidence': confidence,
                    'original_center_x': originalCenterX,
                    'original_center_y': originalCenterY
                }
                foundItems.append(itemInfo)
    except FileNotFoundError:
        print(f"错误: 图片文件未找到 -> {imagePath}")
    except pytesseract.TesseractNotFoundError:
         print("错误: Tesseract OCR 未在指定路径找到。请确保已安装 Tesseract 并正确设置了 'pytesseract.pytesseract_cmd' 的路径。")
    except Exception as e:
        print(f"处理图片时发生未知错误: {e}")
        # 可以在这里添加更详细的错误追踪，例如 import traceback; traceback.print_exc()
    return foundItems

def recognizeNumbersWithPositions(
    imagePath: str,
    relativeRegion: tuple[float, float, float, float],
    psmMode: int = 6,
    oemMode: int = 3,
    upscaleFactor = None,
    threshold: int = 250  # 新增：二值化阈值，默认 128
    ) :
    """
    识别图像指定区域内 'x' 后面的数字，返回数字及其中心坐标。
    (增加了灰度化和二值化预处理)
    Args:
        imagePath (str): 图片文件的完整路径。
        relativeRegion (tuple): 目标区域的相对坐标 (left, top, right, bottom)，范围 0.0 到 1.0。
        psmMode (int): Tesseract 页面分割模式 (Page Segmentation Mode)。
        oemMode (int): Tesseract OCR 引擎模式 (OCR Engine Mode)。
        upscaleFactor (float | None): (可选) 放大倍数。
        threshold (int): (可选) 二值化的阈值，范围 0-255。
    Returns:
        list[tuple[int, tuple[int, int]]] | None: 包含所有识别到的 'x' 后面的整数及其中心坐标的列表。
                                                 如果发生错误则返回 None，如果未找到匹配模式则返回空列表 []。
    """
    # 1. 加载图片 & 验证坐标 & 裁剪
    imgOriginal = Image.open(imagePath)
    width, height = imgOriginal.size
    relX1, relY1, relX2, relY2 = relativeRegion
    absX1, absY1 = int(relX1 * width), int(relY1 * height)
    absX2, absY2 = int(relX2 * width), int(relY2 * height)
    region = imgOriginal.crop((absX1, absY1, absX2, absY2))
    # 2. 预处理
    processedImage = region.convert('L')  # 转换为灰度图像
    # 新增：二值化处理
    def threshold_pixel(pixel):
        return 0 if pixel < threshold else 255
    processedImage = processedImage.point(threshold_pixel) # 使用 point 函数应用阈值
    if upscaleFactor and upscaleFactor > 1.0:
        new_width = int(processedImage.width * upscaleFactor)
        new_height = int(processedImage.height * upscaleFactor)
        processedImage = processedImage.resize((new_width, new_height), Image.Resampling.LANCZOS)
    processedImage = ImageOps.invert(processedImage)
    # 3. Tesseract OCR (获取边界框信息)
    config = f'--psm {psmMode} --oem {oemMode}'
    data = pytesseract.image_to_data(processedImage, config=config, lang='eng', output_type=pytesseract.Output.DICT)
    # 4. 提取 'x' 后面的数字及其位置
    result = []
    for i in range(len(data['text'])):
        text = data['text'][i]
        if re.match(r'^x\d+$', text):  # 确保匹配 "x数字" 模式
            x = data['left'][i]
            y = data['top'][i]
            w = data['width'][i]
            h = data['height'][i]
            # 计算中心坐标 (相对于裁剪后的区域)
            centerX = x + (w // 2)
            centerY = y + (h // 2)
            # 提取数字部分
            number = int(text[1:])  # 从索引 1 开始提取，跳过 'x'
            # 将坐标转换回原始图像的坐标系
            originalCenterX = absX1 + centerX
            originalCenterY = absY1 + centerY
            result.append((number, (originalCenterX, originalCenterY)))
    return result

def getDigitsAll(
        imagePath: str,
        relativeRegion: tuple[float, float, float, float],
        minDistance = 30
):
    currentPath = Path(__file__)
    currentDir = currentPath.parent
    # res = recognizeNumbersWithPositions(imagePath, relativeRegion)

    res = []
    for i in range(10):
        templatePath = (currentDir / ".." / f"res/labels/{i}.png").resolve()
        res1 = findTemplateMulti(imagePath, str(templatePath), relativeRegion, threshold=0.96)
        print(i, res1)
        if len(res1) == 0:
            continue
        for dic in res1:
            pair = (i, (dic['center'][0].item(), dic['center'][1].item()))
            res.append(pair)

    sortedRes = sorted(res, key = lambda pair : pair[1][0])
    digitsXPos = {}
    print(sortedRes)
    flag = -1
    for i in range(len(sortedRes)):
        if flag == i:
            continue
        if i + 1 < len(sortedRes) and sortedRes[i + 1][1][0] - sortedRes[i][1][0] < minDistance:
            digit = sortedRes[i+1][0] + sortedRes[i][0] * 10
            digitsXPos[sortedRes[i][1][0]] = digit
            flag = i + 1
        else:
            digit = sortedRes[i][0]
            digitsXPos[sortedRes[i][1][0]] = digit
    return digitsXPos

def test():
    # res = getDigitsAll("../res/buttons/home_attack3.png",
    #                     relativeRegion=(0.003, 0.831, 0.996, 0.877))
    # print(res)

    res = findAllTextInRelativeRegion("../cache/relogin.png", lang='chi_sim',
                                      minConfidence=10, reverse=True)
    for dic in res:
        print(dic)

    print(checkTextInRelativeRegion("../cache/relogin.png", relativeRegionCoords=(0.24, 0.42, 0.75, 0.66), targetText='连接'))
