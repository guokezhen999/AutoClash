import cv2
import numpy as np
import os
import imutils

def preprocessImage(image, method='blur'):
    """
    对图像进行预处理。

    Args:
        image (numpy.ndarray): 输入图像 (通常是 BGR 格式)。
        method (str): 预处理方法: 'gray', 'blur', 'canny', 'none'.
                      'gray': 转灰度图。
                      'blur': 转灰度图并进行高斯模糊。
                      'canny': 转灰度图，模糊，然后进行 Canny 边缘检测。
                      'none': 不进行处理 (返回原始图像的灰度版本)。

    Returns:
        numpy.ndarray: 预处理后的图像 (灰度图或边缘图)。
    """
    if len(image.shape) == 3: # 如果是彩色图，先转灰度
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else: # 如果已经是单通道（灰度），直接使用
        gray = image

    if method == 'blur':
        # 使用 5x5 的高斯核进行模糊，可以减少噪点
        processed = cv2.GaussianBlur(gray, (5, 5), 0)
    elif method == 'canny':
        # Canny 边缘检测前通常也需要模糊
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        # Canny 的两个阈值可能需要根据图像内容调整
        processed = cv2.Canny(blurred, 50, 150)
    elif method == 'gray':
        processed = gray
    elif method == 'none':
         processed = gray # 至少转为灰度图，因为 matchTemplate 通常在灰度图上效果更好
    else:
        print(f"警告：未知的预处理方法 '{method}'，将仅使用灰度图。")
        processed = gray

    return processed

def findTargetSingle(
        mainImagePath, templateImagePath,
        relativeRegion = (0.0, 0.0, 1.0, 1.0),
        threshold=0.9, # 阈值需要根据实际情况调整，TM_CCOEFF_NORMED 结果接近 1 最好
        scales=np.linspace(0.3, 1.5, 20), # 尝试从 70% 到 130% 缩放，分 30 步
        preprocessingMethod='blur', # 选用 'gray', 'blur', 'canny', 或 'none'
    ):
    """
    在主图像中使用多尺度模板匹配查找模板，包含预处理和结果标注。

    Args:
        mainImagePath (str): 主图像（屏幕截图）的文件路径。
        templateImagePath (str): 模板图像（要查找的元素）的文件路径。
        threshold (float): 匹配得分阈值 (0.0 到 1.0)。
        scales (iterable): 包含要尝试的缩放比例的列表或数组。
        preprocessingMethod (str): 应用于主图和模板的预处理方法。
        debugVisualize (bool): 是否显示带有边界框的调试图像。

    Returns:
        dict or None: 如果找到匹配，返回dict
                        bestMatchDict
                        包含 'topLeft', 'bottomRight', 'center',
                       'confidence', 'scale'。
                       如果未找到匹配，返回 None。
    """
    # --- 1. 加载图像 ---
    mainImagePath = str(mainImagePath)
    templateImagePath = str(templateImagePath)

    if not os.path.exists(mainImagePath):
        print(f"错误：主图像文件未找到: {mainImagePath}")
        return None
    if not os.path.exists(templateImagePath):
        print(f"错误：模板图像文件未找到: {templateImagePath}")
        return None

    mainImageOriginal = cv2.imread(mainImagePath, cv2.IMREAD_COLOR)
    height, width, _ = mainImageOriginal.shape
    relX1, relY1, relX2, relY2 = relativeRegion
    absX1, absY1 = int(relX1 * width), int(relY1 * height)
    absX2, absY2 = int(relX2 * width), int(relY2 * height)
    mainImageOriginal = mainImageOriginal[absY1:absY2, absX1:absX2]
    templateOriginal = cv2.imread(templateImagePath, cv2.IMREAD_COLOR)

    if mainImageOriginal is None:
        print(f"错误：无法加载主图像: {mainImagePath}")
        return None
    if templateOriginal is None:
        print(f"错误：无法加载模板图像: {templateImagePath}")
        return None

    mainH, mainW = mainImageOriginal.shape[:2]
    templateH_orig, templateW_orig = templateOriginal.shape[:2]

    # --- 2. & 3. 预处理主图 ---
    mainProcessed = preprocessImage(mainImageOriginal, method=preprocessingMethod)

    # --- 初始化最佳匹配跟踪变量 ---
    bestMatch = None # 用于存储全局最佳匹配的信息

    # --- 4. 迭代尺度 ---
    for scale in scales:
        # --- 5. 缩放模板 ---
        # 保持宽高比进行缩放
        resizedTemplateOriginal = imutils.resize(templateOriginal, width=int(templateW_orig * scale))
        rH, rW = resizedTemplateOriginal.shape[:2]

        # 如果缩放后的模板比主图还大，或者尺寸无效，则跳过
        if rW > mainW or rH > mainH or rW == 0 or rH == 0:
            continue

        # --- 5. 预处理缩放后的模板 ---
        # 应用与主图相同的预处理
        templateProcessed = preprocessImage(resizedTemplateOriginal, method=preprocessingMethod)

        # --- 6. 模板匹配 ---
        # 确保预处理后的图像是单通道的 (灰度或边缘图)
        if len(mainProcessed.shape) >= 3 or len(templateProcessed.shape) >= 3:
             print(f"错误：预处理后的图像不是单通道！主图 shape: {mainProcessed.shape}, 模板 shape: {templateProcessed.shape}")
             return None # 或者直接返回错误

        matchMethod = cv2.TM_CCOEFF_NORMED # 归一化相关系数匹配，结果越接近1越好
        resultMap = cv2.matchTemplate(mainProcessed, templateProcessed, matchMethod)

        # --- 7. 查找当前尺度的最佳匹配 ---
        minVal, maxVal, minLoc, maxLoc = cv2.minMaxLoc(resultMap)

        # 对于 TM_CCOEFF_NORMED, 我们关心 maxVal 和 maxLoc
        currentScore = maxVal
        currentTopLeft = maxLoc

        # --- 8. 更新全局最佳匹配 ---
        if currentScore >= threshold:
            # print(f"  尺度 {scale:.2f}: 找到潜在匹配，得分 {currentScore:.4f}")
            # 如果这是第一个超过阈值的匹配，或者当前得分比已找到的最佳匹配还要高
            if bestMatch is None or currentScore > bestMatch['confidence']:
                # 计算坐标
                topLeft = (currentTopLeft[0] + absX1, currentTopLeft[1] + absY1)
                bottomRight = (topLeft[0] + rW, topLeft[1] + rH)
                centerX = topLeft[0] + rW // 2
                centerY = topLeft[1] + rH // 2
                centerPos = (centerX, centerY)

                print(f"==> 更新最佳匹配: 尺度 {scale:.2f}, 得分 {currentScore:.4f}, 左上角 {topLeft}")

                bestMatch = {
                    'topLeft': topLeft,
                    'bottomRight': bottomRight,
                    'center': centerPos,
                    'confidence': currentScore,
                    'scale': scale,
                    'width': rW,
                    'height': rH
                }

    # --- 9. 标注结果 (如果找到匹配) ---
    if bestMatch is not None:
        return bestMatch
    else:
        print("\n匹配完成，但在所有尝试的尺度下均未找到满足阈值的匹配。")
        return None

def nonMaxSuppression(boxes, scores, overlapThresh):
    """
    应用非极大值抑制来过滤重叠的边界框。
    Args:
        boxes (list of lists/tuples): 边界框列表，格式为 [x1, y1, x2, y2] 或 (x1, y1, x2, y2)。
        scores (list of floats): 每个边界框对应的置信度得分。
        overlapThresh (float): IoU (Intersection over Union) 阈值，用于判断是否重叠。
    Returns:
        list: 经过抑制后保留下来的边界框列表。
        list: 对应的保留下来的得分列表。
        list: 对应的保留下来的索引列表 (相对于原始输入)。
    """
    if len(boxes) == 0:
        return [], [], []
    # 将边界框转换为 NumPy 数组，数据类型设为 float 以便计算 IoU
    boxes = np.array(boxes, dtype="float")
    scores = np.array(scores, dtype="float")
    # 获取边界框坐标
    x1 = boxes[:, 0]
    y1 = boxes[:, 1]
    x2 = boxes[:, 2]
    y2 = boxes[:, 3]
    # 计算边界框面积
    area = (x2 - x1 + 1) * (y2 - y1 + 1) # +1 防止除零错误或面积为0
    # 根据得分对边界框进行排序（获取索引）
    idxs = np.argsort(scores)[::-1] # 从高到低排序
    pick_indices = [] # 用于存储最终保留的边界框的原始索引
    # 循环直到索引列表为空
    while len(idxs) > 0:
        # 获取得分最高的框的索引，并将其添加到 pick 列表中
        last = len(idxs) - 1
        i = idxs[last]
        pick_indices.append(i)
        # 计算当前最高分框与其他所有框的 IoU
        # 找到相交区域的左上角 (xx1, yy1) 和右下角 (xx2, yy2)
        xx1 = np.maximum(x1[i], x1[idxs[:last]])
        yy1 = np.maximum(y1[i], y1[idxs[:last]])
        xx2 = np.minimum(x2[i], x2[idxs[:last]])
        yy2 = np.minimum(y2[i], y2[idxs[:last]])
        # 计算相交区域的宽度和高度
        w = np.maximum(0, xx2 - xx1 + 1)
        h = np.maximum(0, yy2 - yy1 + 1)
        # 计算相交区域面积
        intersection = w * h
        # 计算 IoU：相交面积 / (框A面积 + 框B面积 - 相交面积)
        iou = intersection / (area[i] + area[idxs[:last]] - intersection + 1e-6) # 加 epsilon 防除零
        # 找到所有 IoU 大于阈值的框（包括当前框自身，但它会被删除）
        # 保留 IoU 小于等于阈值的框的索引
        idxs_to_keep = np.where(iou <= overlapThresh)[0]
        # 从 idxs 中删除当前框和所有重叠度高的框，只保留不怎么重叠的框的索引以进行下一轮
        # 注意：idxs_to_keep 是相对于 idxs[:last] 的索引，所以用它来选择 idxs[:last] 中的元素
        idxs = idxs[idxs_to_keep]
    # 从原始 boxes 和 scores 中选出被保留的项
    finalBoxes = boxes[pick_indices].astype("int") # 转回整数坐标
    finalScores = scores[pick_indices]
    return finalBoxes.tolist(), finalScores.tolist(), pick_indices


def findTemplateMulti(
        mainImagePath,
        templateImagePath,
        relativeRegion = (0.0, 0.0, 1.0, 1.0),
        threshold=0.9, # 查找多个目标时，阈值通常需要设置得更高些
        scales=np.linspace(0.5, 1.2, 25), # 调整尺度范围和步长可能需要根据实际情况
        preprocessingMethod='blur',
        nmsOverlapThresh=0.3, # NMS 的 IoU 阈值，越小表示重叠容忍度越低
    ):
    """
    在主图像中使用多尺度模板匹配查找模板的所有实例，应用 NMS 并标注结果。
    Args:
        mainImagePath (str): 主图像（屏幕截图）的文件路径。
        templateImagePath (str): 模板图像（要查找的元素）的文件路径。
        threshold (float): 匹配得分阈值 (0.0 到 1.0)。只有高于此值的才被考虑。
        scales (iterable): 包含要尝试的缩放比例的列表或数组。
        preprocessingMethod (str): 应用于主图和模板的预处理方法。
        nmsOverlapThresh (float): 非极大值抑制的 IoU 阈值 (0.0 到 1.0)。
        debugVisualize (bool): 是否显示带有边界框的调试图像。
    Returns:
        tuple or None: 如果找到匹配，返回一个元组:
                       (finalMatchList, annotatedImage)
                       其中 finalMatchList 是一个列表，每个元素是一个包含
                       'topLeft', 'bottomRight', 'center', 'confidence', 'scale' 的字典。
                       annotatedImage 是带有所有匹配标注的原始主图像副本。
                       如果未找到匹配，返回 ([], mainImageOriginal) 或 None（取决于你的偏好）。
                       这里我们返回 ([], mainImageOriginal) 以便总是能获取图像。
    """
    # --- 1. 加载图像 ---
    if not os.path.exists(mainImagePath):
        print(f"错误：主图像文件未找到: {mainImagePath}")
        return [] # 返回空列表和 None 图像
    if not os.path.exists(templateImagePath):
        print(f"错误：模板图像文件未找到: {templateImagePath}")
        return []
    mainImageOriginal = cv2.imread(mainImagePath, cv2.IMREAD_COLOR)
    height, width, _ = mainImageOriginal.shape
    relX1, relY1, relX2, relY2 = relativeRegion
    absX1, absY1 = int(relX1 * width), int(relY1 * height)
    absX2, absY2 = int(relX2 * width), int(relY2 * height)
    mainImageOriginal = mainImageOriginal[absY1:absY2, absX1:absX2]
    templateOriginal = cv2.imread(templateImagePath, cv2.IMREAD_COLOR)
    if mainImageOriginal is None:
        print(f"错误：无法加载主图像: {mainImagePath}")
        return []
    if templateOriginal is None:
        print(f"错误：无法加载模板图像: {templateImagePath}")
        return []
    mainH, mainW = mainImageOriginal.shape[:2]
    templateH_orig, templateW_orig = templateOriginal.shape[:2]
    # --- 2. & 3. 预处理主图 ---
    print(f"对主图应用预处理方法: '{preprocessingMethod}'")
    try:
        mainProcessed = preprocessImage(mainImageOriginal, method=preprocessingMethod)
        if len(mainProcessed.shape) >= 3: # 确保预处理后是单通道
            print(f"错误：主图预处理后不是单通道！Shape: {mainProcessed.shape}")
            # 尝试强制转灰度
            mainProcessed = cv2.cvtColor(mainProcessed, cv2.COLOR_BGR2GRAY) if mainProcessed.shape[2] == 3 else cv2.cvtColor(mainProcessed, cv2.COLOR_BGRA2GRAY)
            print(f"已强制转换为主图灰度图。")
    except ValueError as e:
         print(f"主图预处理错误: {e}")
         return [] # 返回空列表和原始图像
    except Exception as e:
         print(f"主图预处理时发生未知错误: {e}")
         return []
    # --- 初始化存储所有潜在匹配的列表 ---
    allPotentialMatches = [] # 存储所有尺度下超过阈值的匹配 (包含坐标、得分、尺度等)
    print(f"开始在 {len(scales)} 个尺度上进行模板匹配...")
    # --- 4. 迭代尺度 ---
    for scale in scales:
        # --- 5. 缩放模板 ---
        try:
            # 保持宽高比进行缩放
            resizedTemplateOriginal = imutils.resize(templateOriginal, width=int(templateW_orig * scale))
        except Exception as e:
            print(f"  跳过尺度 {scale:.2f}: 缩放时出错 - {e}")
            continue
        rH, rW = resizedTemplateOriginal.shape[:2]
        # 如果缩放后的模板比主图还大，或者尺寸无效，则跳过
        if rW > mainW or rH > mainH or rW <= 0 or rH <= 0:
            # print(f"  跳过尺度 {scale:.2f}: 模板尺寸 ({rW}x{rH}) 无效或超出主图 ({mainW}x{mainH})")
            continue
        # --- 5. 预处理缩放后的模板 ---
        try:
            templateProcessed = preprocessImage(resizedTemplateOriginal, method=preprocessingMethod)
            if len(templateProcessed.shape) >= 3: # 确保预处理后是单通道
                print(f"错误：尺度 {scale:.2f} 的模板预处理后不是单通道！Shape: {templateProcessed.shape}")
                templateProcessed = cv2.cvtColor(templateProcessed, cv2.COLOR_BGR2GRAY) if templateProcessed.shape[2] == 3 else cv2.cvtColor(templateProcessed, cv2.COLOR_BGRA2GRAY)
                print(f"已强制转换为模板灰度图。")
        except ValueError as e:
             print(f"模板预处理错误 (尺度 {scale:.2f}): {e}")
             continue # 跳过这个尺度
        except Exception as e:
             print(f"模板预处理时发生未知错误 (尺度 {scale:.2f}): {e}")
             continue
        # --- 6. 模板匹配 ---
        matchMethod = cv2.TM_CCOEFF_NORMED
        try:
            resultMap = cv2.matchTemplate(mainProcessed, templateProcessed, matchMethod)
        except cv2.error as e:
            print(f"  跳过尺度 {scale:.2f}: cv2.matchTemplate 失败 - {e}")
            print(f"    主图 shape: {mainProcessed.shape}, 类型: {mainProcessed.dtype}")
            print(f"    模板 shape: {templateProcessed.shape}, 类型: {templateProcessed.dtype}")
            continue
        # --- 7. 查找当前尺度的所有高分匹配点 ---
        # resultMap 的值范围是 [-1, 1] 或 [0, 1] 取决于方法，TM_CCOEFF_NORMED 是 [-1, 1]
        # 但通常我们只关心正相关，所以 threshold 一般 > 0
        loc = np.where(resultMap >= threshold)
        # loc 是一个元组 (row_indices, column_indices)
        count = 0
        for pt in zip(*loc[::-1]): # zip(*loc[::-1]) 会生成 (x, y) 对
            topLeft = pt
            score = resultMap[pt[1], pt[0]] # resultMap 是 (h, w) 索引，pt 是 (x, y)
            # 计算坐标
            bottomRight = (topLeft[0] + rW + absX1, topLeft[1] + rH + absY1)
            centerX = topLeft[0] + rW // 2 + absX1
            centerY = topLeft[1] + rH // 2 + absY1
            centerPos = (centerX, centerY)
            matchInfo = {
                'topLeft': topLeft,
                'bottomRight': bottomRight,
                'center': centerPos,
                'confidence': score,
                'scale': scale,
                'width': rW,
                'height': rH,
                # NMS 需要 [x1, y1, x2, y2] 格式的 box
                'box_for_nms': [topLeft[0], topLeft[1], bottomRight[0], bottomRight[1]]
            }
            allPotentialMatches.append(matchInfo)
            count += 1
        if count > 0:
            print(f"  尺度 {scale:.2f}: 找到 {count} 个潜在匹配点 (得分 >= {threshold})")
    print(f"\n总共找到 {len(allPotentialMatches)} 个潜在匹配点（跨所有尺度，应用 NMS 前）。")
    # --- 8. 应用非极大值抑制 (NMS) ---
    if not allPotentialMatches:
        print("未找到任何满足阈值的匹配项。")
        return [] # 返回空列表和原始图像副本
    # 准备 NMS 需要的数据
    boxes_for_nms = [m['box_for_nms'] for m in allPotentialMatches]
    scores_for_nms = [m['confidence'] for m in allPotentialMatches]
    print(f"应用 NMS (IoU 阈值: {nmsOverlapThresh})...")
    try:
        finalBoxes, finalScores, finalIndices = nonMaxSuppression(boxes_for_nms, scores_for_nms, nmsOverlapThresh)
    except Exception as e:
        print(f"NMS 过程中出错: {e}")
        print("将跳过 NMS，返回所有潜在匹配项。这可能导致大量重叠框。")
        # 可选：如果不进行NMS，直接使用 allPotentialMatches 作为结果
        finalMatchList = allPotentialMatches
        # 或者，如果 NMS 失败则返回错误
        # return [], mainImageOriginal.copy()
    else:
         print(f"NMS 完成，保留了 {len(finalIndices)} 个匹配项。")
         # 根据 NMS 保留的索引，构建最终的匹配列表
         finalMatchList = [allPotentialMatches[i] for i in finalIndices]
    return finalMatchList

def isGrayscaleByConversion(image, threshold=0.95):
    """
    通过比较转换前后的图像来判断是否为灰度图像。

    Args:
        image: 输入图像 (NumPy 数组，BGR 格式)。
        threshold: 相似度阈值。如果转换后的图像与原始图像的相似度高于此值，则认为原始图像是灰度图像 (默认为 0.95)。

    Returns:
        如果图像是灰度图像，则返回 True；否则返回 False。
    """
    if len(image.shape) != 3 or image.shape[2] != 3:
        print("错误：该方法仅适用于彩色图像。")
        return False

    grayImage = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)  # 转换为灰度图像
    bgrImage = cv2.cvtColor(grayImage, cv2.COLOR_GRAY2BGR)  # 转换回 BGR 图像

    # 计算图像的相似度
    similarity = np.sum(np.equal(image, bgrImage)) / image.size
    print("相似度=", similarity)

    # 如果相似度高于阈值，则认为图像是灰度图像
    if similarity > threshold:
        return True
    else:
        return False

def test():
    img_path = "../cache/giant_cannon_4_test.png"
    template_path = '../res/capital/defence/giant_cannon_4.png'
    findTargetSingle(img_path, template_path)

